"""
API endpoints for chapters.
"""
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

from .models import Chapter
from .tasks import generate_chapter


class ChapterDetailView(APIView):
    """GET /api/chapter/<chapter_id>/ — status, content, choices."""
    permission_classes = [IsAuthenticated]

    def get(self, request: Request, chapter_id: int) -> Response:
        chapter = Chapter.objects.filter(
            pk=chapter_id,
            story__user=request.user
        ).select_related('story').first()

        if not chapter:
            return Response(
                {'detail': 'Not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        return Response({
            'id': chapter.id,
            'story_id': chapter.story_id,
            'chapter_number': chapter.chapter_number,
            'status': chapter.status,
            'content': chapter.content,
            'choices': chapter.choices,
        })


class ChapterChooseView(APIView):
    """POST /api/chapter/<chapter_id>/choose/ — handle selected choice."""
    permission_classes = [IsAuthenticated]

    def post(self, request: Request, chapter_id: int) -> Response:
        chapter = Chapter.objects.filter(
            pk=chapter_id,
            story__user=request.user
        ).select_related('story').first()

        if not chapter:
            return Response(
                {'detail': 'Not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        choice = request.data.get('choice') or request.data.get('choice_text', '')
        if not isinstance(choice, str):
            choice = str(choice)

        next_number = chapter.chapter_number + 1
        story = chapter.story

        new_chapter, created = Chapter.objects.get_or_create(
            story=story,
            chapter_number=next_number,
            defaults={'status': Chapter.Status.PENDING},
        )

        generate_chapter.delay(
            story_id=story.id,
            chapter_number=next_number,
            prev_choice=choice.strip() or None,
        )

        return Response({
            'created': created,
            'chapter_id': new_chapter.id,
            'chapter_number': next_number,
        }, status=status.HTTP_201_CREATED)
