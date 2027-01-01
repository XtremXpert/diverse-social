"""Notifications in-app des publications, commentaires et réactions (social_notifications).

* une publication d'un membre prévient les personnes qui l'ont dans leur cercle de confiance
  et les membres de ses relations acceptées (type ``post_new``) ;
* un commentaire sur une publication prévient son auteur (``post_comment``) ;
* une réaction sur une publication prévient son auteur (``post_like``).

Les notifications sont créées par ``club_social_profile.notification._notify`` : le même canal
que les autres notifications du site, d'où partent aussi les notifications de l'application
mobile (``social_mobile_push``).
"""
from odoo import _, api, models


class SocialBasePostNotification(models.Model):
    _inherit = 'social_base.post'

    @api.model_create_multi
    def create(self, vals_list):
        posts = super().create(vals_list)
        posts.filtered(lambda p: p.state == 'published')._notify_circle_publication()
        return posts

    def write(self, vals):
        previous = {post.id: post.state for post in self}
        result = super().write(vals)
        if 'state' in vals:
            self.filtered(lambda p: previous.get(p.id) != 'published' and p.state == 'published'
                          )._notify_circle_publication()
        return result

    def _notify_circle_publication(self):
        """Prévient les propriétaires des cercles qui contiennent l'auteur et les membres de ses relations."""
        env = self.env
        Profile = env['club_social_profile.profile']
        Notif = env['club_social_profile.notification']
        for post in self.sudo():
            author = post.author_id
            if not author or not author.has_group('social_base.group_social_user'):
                continue
            recipients = env['res.users']
            if 'social_circles.circle' in env:
                circles = env['social_circles.circle'].sudo().search([('member_ids', 'in', [author.id])])
                recipients |= circles.profile_id.user_id
            if 'social_relation.relation' in env:
                relations = env['social_relation.relation'].sudo().search([
                    ('state', '=', 'active'),
                    ('member_ids', 'any', [('user_id', '=', author.id), ('state', '=', 'accepted')]),
                ])
                recipients |= relations.accepted_user_ids
            blocked = env['social_safety.block'].sudo().get_blocked_ids_for(author)
            recipients = (recipients - author).filtered(
                lambda u: u.active and u.id not in blocked and u.has_group('social_base.group_social_user'))
            for user in recipients:
                Notif._notify(
                    user_id=user.id, actor_id=author.id, notif_type='post_new',
                    body=_("%(name)s a partagé une publication.",
                           name=Profile._display_name_for_user(author)),
                    ref_model='social_base.post', ref_id=post.id)


class SocialBaseCommentNotification(models.Model):
    _inherit = 'social_base.comment'

    @api.model_create_multi
    def create(self, vals_list):
        comments = super().create(vals_list)
        Notif = self.env['club_social_profile.notification']
        Profile = self.env['club_social_profile.profile']
        for comment in comments.sudo():
            post, author = comment.post_id, comment.author_id
            if not post or not post.author_id or not author or post.author_id == author:
                continue
            Notif._notify(
                user_id=post.author_id.id, actor_id=author.id, notif_type='post_comment',
                body=_("%(name)s a commenté votre publication.",
                       name=Profile._display_name_for_user(author)),
                ref_model='social_base.post', ref_id=post.id)
        return comments


class SocialBaseReactionNotification(models.Model):
    _inherit = 'social_base.reaction'

    @api.model_create_multi
    def create(self, vals_list):
        # ``create`` réutilise la réaction existante quand on change de type : seule une
        # réaction nouvelle (identifiant au-delà du dernier connu) mérite une notification.
        last_id = self.sudo().search([], order='id desc', limit=1).id or 0
        reactions = super().create(vals_list)
        Notif = self.env['club_social_profile.notification']
        Profile = self.env['club_social_profile.profile']
        for reaction in reactions.sudo().filtered(lambda r: r.id > last_id and r.post_id):
            post, author = reaction.post_id, reaction.user_id
            if not post.author_id or not author or post.author_id == author:
                continue
            Notif._notify(
                user_id=post.author_id.id, actor_id=author.id, notif_type='post_like',
                body=_("%(name)s a réagi à votre publication.",
                       name=Profile._display_name_for_user(author)),
                ref_model='social_base.post', ref_id=post.id)
        return reactions
