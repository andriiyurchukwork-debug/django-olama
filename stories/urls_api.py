from django.urls import path

from . import api

app_name = 'api'

urlpatterns = [
    path('chapter/<int:chapter_id>/', api.ChapterDetailView.as_view(), name='chapter_detail'),
    path('chapter/<int:chapter_id>/choose/', api.ChapterChooseView.as_view(), name='chapter_choose'),
]
