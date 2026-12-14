from django.contrib.admin.apps import AdminConfig


class RoamNestAdminConfig(AdminConfig):
    default_site = "config.admin_site.RoamNestAdminSite"
