from django.urls import path

from . import views

urlpatterns = [
    # Fixed by the brief
    path("health", views.health),
    path("import", views.import_reviews),
    path("export/labels.csv", views.export_labels),
    path("ask", views.ask),
    # Used by the dashboard
    path("status", views.status),
    path("filters", views.filter_options),
    path("themes", views.themes),
    path("trends", views.trends),
    path("reviews", views.review_list),
    path("batches/<int:batch_id>/retry", views.retry_batch),
]
