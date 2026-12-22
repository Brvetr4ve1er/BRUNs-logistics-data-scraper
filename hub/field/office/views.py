from django.http import HttpResponse

from field.login import role_required


@role_required("can_review")
def inbox(request):
    return HttpResponse("Inbox")
