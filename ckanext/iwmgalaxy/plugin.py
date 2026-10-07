from ckan.plugins import toolkit, SingletonPlugin, implements
from ckan.plugins.interfaces import IConfigurer, IBlueprint, ITemplateHelpers
from . import helpers, views


class IwmGalaxyPlugin(SingletonPlugin):
    implements(IConfigurer)
    implements(IBlueprint)
    implements(ITemplateHelpers)

    # IConfigurer

    def update_config(self, config):
        toolkit.add_template_directory(config, "templates")

    def update_config_schema(self, schema):
        ignore_missing = toolkit.get_validator("ignore_missing")
        unicode_safe = toolkit.get_validator("unicode_safe")
        for key in (
            "ckanext.iwmgalaxy.org_names",
            "ckanext.iwmgalaxy.galaxy_url",
            "ckanext.iwmgalaxy.galaxy_api_key",
            "ckanext.iwmgalaxy.ssl_verify",
        ):
            schema.update({key: [ignore_missing, unicode_safe]})
        return schema

    # IBlueprint

    def get_blueprint(self):
        return views.get_blueprint()

    # ITemplateHelpers

    def get_helpers(self):
        return {
            "galaxy_is_galaxy_org": helpers.is_galaxy_org,
            "galaxy_user_can_export": helpers.user_can_export,
            "galaxy_get_url": helpers.get_galaxy_url,
            "galaxy_user_has_key": helpers.current_user_has_galaxy_key,
        }
