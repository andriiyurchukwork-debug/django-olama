from django.urls import path
from django.contrib.auth import views as auth_views

from . import views

app_name = 'stories'

urlpatterns = [
    path('', views.home_view, name='home'),
    path('stories/', views.story_list, name='story_list'),
    path('story/<int:story_id>/', views.story_detail, name='story_detail'),
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
]
