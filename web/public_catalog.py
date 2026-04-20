from __future__ import annotations

from django.db.models import QuerySet

from .models import DataSourceType, Destination, VerificationStatus


def public_destination_queryset(
    queryset: QuerySet[Destination] | None = None,
) -> QuerySet[Destination]:
    base_queryset = queryset if queryset is not None else Destination.objects.all()
    return (
        base_queryset.filter(
            budget_profile__verification_status=VerificationStatus.APPROVED,
            budget_profile__sources__source_type__in=(
                DataSourceType.OFFICIAL,
                DataSourceType.PROVIDER,
                DataSourceType.ADMIN_REVIEWED,
            ),
        )
        .exclude(category="District Guide")
        .exclude(district__iexact="Countrywide")
        .exclude(district__icontains="Province")
        .exclude(province__iexact="Nepal")
        .exclude(image_url__icontains="images.unsplash.com")
        .distinct()
    )
