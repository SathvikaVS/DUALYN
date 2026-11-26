import json
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.shortcuts import redirect, render, get_object_or_404
from django.http import JsonResponse, Http404
from django.urls import reverse

from recommendations.models import RoadmapItem
from .forms import FeedbackForm
from .models import Feedback, RecommendationRating


def is_staff_or_admin(user) -> bool:
    """Helper to check if a user has staff or admin privileges."""
    if not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    role_profile = getattr(user, 'role_profile', None)
    if role_profile and role_profile.role == 'admin':
        return True
    return False


@login_required
def submit_feedback_view(request):
    if request.method == 'POST':
        form = FeedbackForm(request.POST)
        if form.is_valid():
            feedback = form.save(commit=False)
            feedback.user = request.user
            feedback.save()
            messages.success(request, 'Thank you — your feedback has been sent.')
            return redirect('feedback:submit')
    else:
        form = FeedbackForm()

    return render(request, 'feedback/submit.html', {'form': form})


@login_required
@require_POST
def rate_roadmap_item_view(request, item_id):
    """
    Submits or updates a student's 'Was this helpful?' rating for a roadmap item.
    Enforces student data isolation: item must belong to the student's own analysis.
    """
    item = get_object_or_404(
        RoadmapItem,
        pk=item_id,
        roadmap__analysis__student=request.user
    )

    helpful_raw = request.POST.get('helpful')
    if helpful_raw is None and request.body:
        try:
            body_data = json.loads(request.body.decode('utf-8'))
            helpful_raw = body_data.get('helpful')
        except Exception:
            pass

    if isinstance(helpful_raw, bool):
        helpful = helpful_raw
    else:
        helpful = str(helpful_raw).lower() in ('true', '1', 'yes', 'up')

    rating, created = RecommendationRating.objects.update_or_create(
        student=request.user,
        roadmap_item=item,
        defaults={'helpful': helpful}
    )

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
        return JsonResponse({
            'status': 'ok',
            'item_id': item.pk,
            'helpful': rating.helpful,
            'created': created,
        })

    analysis_pk = item.roadmap.analysis_id
    messages.success(request, 'Thank you for your rating!')
    return redirect(f"{reverse('analysis:report', kwargs={'pk': analysis_pk})}#roadmap-item-{item.pk}")


def recommendation_triage_view(request):
    """
    Staff-only triage page showing roadmap items grouped by skill with helpful/unhelpful counts.
    Sorted worst first, displaying only skills with at least 3 ratings.
    Returns 404 for non-staff / non-admin users.
    """
    if not is_staff_or_admin(request.user):
        raise Http404("Page not found")

    ratings = (
        RecommendationRating.objects
        .select_related('roadmap_item__skill_gap__skill', 'roadmap_item')
        .all()
    )

    skills_data = {}
    for r in ratings:
        skill = r.roadmap_item.skill_gap.skill
        if skill.id not in skills_data:
            skills_data[skill.id] = {
                'skill': skill,
                'helpful_count': 0,
                'unhelpful_count': 0,
                'total_ratings': 0,
                'items_map': {},
            }
        entry = skills_data[skill.id]
        if r.helpful:
            entry['helpful_count'] += 1
        else:
            entry['unhelpful_count'] += 1
        entry['total_ratings'] += 1

        item = r.roadmap_item
        if item.id not in entry['items_map']:
            entry['items_map'][item.id] = {
                'item': item,
                'helpful_count': 0,
                'unhelpful_count': 0,
                'total_ratings': 0,
            }
        item_entry = entry['items_map'][item.id]
        if r.helpful:
            item_entry['helpful_count'] += 1
        else:
            item_entry['unhelpful_count'] += 1
        item_entry['total_ratings'] += 1

    # Filter: only skills with at least 3 ratings
    filtered_skills = [
        data for data in skills_data.values()
        if data['total_ratings'] >= 3
    ]

    for data in filtered_skills:
        data['helpful_ratio'] = data['helpful_count'] / data['total_ratings']
        data['helpful_percentage'] = round(data['helpful_ratio'] * 100, 1)

        # Collect and sort items under this skill (worst first)
        item_list = list(data['items_map'].values())
        for it in item_list:
            it['helpful_ratio'] = it['helpful_count'] / it['total_ratings'] if it['total_ratings'] else 0
            it['helpful_percentage'] = round(it['helpful_ratio'] * 100, 1) if it['total_ratings'] else 0
        item_list.sort(key=lambda x: (x['helpful_ratio'], -x['unhelpful_count']))
        data['items'] = item_list

    # Sort skills worst first (lowest helpful ratio first, tiebreak on most unhelpful, total ratings, name)
    filtered_skills.sort(key=lambda x: (
        x['helpful_ratio'],
        -x['unhelpful_count'],
        -x['total_ratings'],
        x['skill'].name
    ))

    return render(request, 'feedback/triage.html', {
        'skills': filtered_skills,
    })
