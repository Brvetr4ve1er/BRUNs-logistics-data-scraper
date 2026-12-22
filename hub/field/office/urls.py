from django.urls import path

from field.login import confirm_password

from . import approve, cases, delete, export, inbox, people, phones, review, system

app_name = "office"
urlpatterns = [
    path("", inbox.inbox, name="inbox"),
    path("confirm-password/", confirm_password, name="confirm-password"),
    path("next/", review.next_document, name="next"),
    path("documents/<uuid:pk>/", review.document, name="document"),
    path("documents/<uuid:pk>/fields/<slug:name>/", review.field, name="field"),
    path("documents/<uuid:pk>/type/", review.change_type, name="change-type"),
    path("documents/<uuid:pk>/read-again/", review.read_again, name="read-again"),
    path("documents/<uuid:pk>/reject/", review.reject, name="reject"),
    path("documents/<uuid:pk>/reopen/", review.reopen, name="reopen"),
    path("documents/<uuid:pk>/approve/", approve.approve, name="approve"),
    path("documents/<uuid:pk>/delete/", delete.document, name="delete-document"),
    path("photos/<uuid:pk>/", review.photo, name="photo"),
    path("unfiled/<uuid:pk>/", review.unfiled, name="unfiled"),
    path("unfiled/<uuid:pk>/delete/", delete.unfiled, name="delete-unfiled"),
    path("people/", people.people, name="people"),
    path("people/<int:pk>/", people.person, name="person"),
    path("people/<int:pk>/merge/<int:other>/", people.merge, name="merge"),
    path("people/<int:pk>/delete/", delete.person, name="delete-person"),
    path("families/", cases.cases, name="cases"),
    path("families/<int:pk>/", cases.case, name="case"),
    path("families/<int:pk>/status/", cases.case_status, name="case-status"),
    path("families/<int:pk>/people/", cases.add_person, name="add-person"),
    path("families/<int:pk>/people/<int:person_id>/", cases.case_person, name="case-person"),
    path("families/<int:pk>/delete/", delete.case, name="delete-case"),
    path("phones/", phones.phones, name="phones"),
    path("phones/new/", phones.new_code, name="new-code"),
    path("phones/<uuid:pk>/revoke/", phones.revoke, name="revoke"),
    path("export/", export.export, name="export"),
    path("system/", system.system, name="system"),
]
