from ckan.plugins import toolkit, SingletonPlugin, implements
from ckan.plugins.interfaces import IConfigurer, IBlueprint, ITemplateHelpers, IConfigDeclaration
from . import helpers, views


class IwmGalaxyPlugin(SingletonPlugin):
    implements(IConfigurer)
    implements(IBlueprint)
    implements(ITemplateHelpers)
    implements(IConfigDeclaration)

    # IConfigurer

    def update_config(self, config):
        toolkit.add_template_directory(config, "templates")

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate("ckanext-iwmgalaxy settings")
        declaration.declare(key["ckanext.iwmgalaxy.org_names"])
        declaration.declare(key["ckanext.iwmgalaxy.galaxy_url"])
        declaration.declare(key["ckanext.iwmgalaxy.galaxy_api_key"])
        declaration.declare(key["ckanext.iwmgalaxy.ssl_verify"])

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
