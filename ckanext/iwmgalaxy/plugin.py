from __future__ import annotations

import ckan.plugins as plugins
import ckan.plugins.toolkit as toolkit

from ckanext.iwmgalaxy import helpers, views


class IwmGalaxyPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.ITemplateHelpers)

    # ------------------------------------------------------------------ #
    # IConfigurer                                                          #
    # ------------------------------------------------------------------ #
    def update_config(self, config):
        toolkit.add_template_directory(config, "templates")

    def update_config_schema(self, schema):
        """Declare all ckanext.iwmgalaxy.* config keys."""
        ignore_missing = toolkit.get_validator("ignore_missing")
        unicode_safe   = toolkit.get_validator("unicode_safe")
        v = [ignore_missing, unicode_safe]
        for key in [
            "ckanext.iwmgalaxy.org_names",
            "ckanext.iwmgalaxy.galaxy_url",
            "ckanext.iwmgalaxy.galaxy_api_key",
            "ckanext.iwmgalaxy.ssl_verify",
        ]:
            schema.update({key: v})
        return schema

    # ------------------------------------------------------------------ #
    # IBlueprint                                                           #
    # ------------------------------------------------------------------ #
    def get_blueprint(self):
        return views.get_blueprint()

    # ------------------------------------------------------------------ #
    # ITemplateHelpers                                                     #
    # ------------------------------------------------------------------ #
    def get_helpers(self):
        return {
            "galaxy_is_galaxy_org":   helpers.is_galaxy_org,
            "galaxy_user_can_export": helpers.user_can_export,
            "galaxy_get_url":         helpers.get_galaxy_url,
            "galaxy_user_has_key":    helpers.current_user_has_galaxy_key,
        }
