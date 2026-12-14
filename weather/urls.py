from django.urls import path

from . import views

urlpatterns = [
    path("", views.index),
    path("api/search", views.search),
    path("api/report", views.report),
    path("api/reports/<uuid:report_id>", views.report_detail),
    path("api/reports/<uuid:report_id>/save", views.save_report),
    path("api/reports/<uuid:report_id>/explain", views.explain),
    path("api/reports/<uuid:report_id>/files/<str:name>", views.report_file),
    path("api/saved", views.saved),
    path("api/health", views.health),
]
