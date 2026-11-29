import html

STUDIO = "YogaYogaYo"
CONTACT = "vicgoodhart@gmail.com"
UPDATED = "29 November 2026"

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} - {studio}</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:720px;margin:0 auto;padding:24px;color:#1f2421}}h1{{color:#0f766e}}</style>
</head><body>
<h1>{title}</h1>
<p><em>Last updated {updated}.</em></p>
{body}
<p>Contact: <a href="mailto:{contact}">{contact}</a></p>
</body></html>"""

PRIVACY_BODY = """
<h2>What this app is</h2>
<p>{studio} is a small internal tool used by the studio to plan, review and publish posts to its Instagram account, and to
answer routine comments. Only the studio's two accounts can sign in.</p>
<h2>What we collect</h2>
<ul>
<li>The studio's Instagram account: its username, an access token (stored encrypted), and its recent posts, read so that
the app can learn the studio's tone and visual style.</li>
<li>Comments on the studio's posts, and the replies the app sends to them.</li>
<li>Class sets and photos the studio keeps in its Google Drive folders. The app reads these folders and stores short
summaries and the photo details it needs.</li>
<li>Sign-in details for the two studio accounts (passwords are never stored in plain text) and an audit log of actions.</li>
</ul>
<h2>How it is used</h2>
<p>To draft captions, choose photos, post to Instagram after a person has approved the post, and answer routine
comments. Nothing is posted or sent without a person's approval, apart from the routine comment replies the studio has
approved in advance.</p>
<h2>Who processes the data</h2>
<ul>
<li>Meta (Instagram) for publishing and comments.</li>
<li>Google Drive for the studio's folders.</li>
<li>Anthropic and TogetherAI for drafting, summarising and reading images. Images and text are sent to them only for
those purposes.</li>
</ul>
<h2>How long it is kept</h2>
<p>Database and audit-log backups are kept for 14 days. Posts and summaries stay for as long as the studio uses the app.</p>
<h2>Deleting your data</h2>
<p>To ask for your data to be deleted, including comments and anything the app has stored about your Instagram account,
email {contact} from the email address that is linked to the account.</p>
"""

TERMS_BODY = """
<h2>Use</h2>
<p>{studio} uses this app for its own posts. Access is limited to the studio's two accounts. Do not share sign-in details.</p>
<h2>Posting</h2>
<p>Posts are shown for review before they are published. The studio is responsible for what it publishes, and for
complying with Instagram's community guidelines and terms.</p>
<h2>Availability</h2>
<p>The app is provided as is, without a guarantee of uptime. Posting can be paused at any time from the app.</p>
<h2>Changes</h2>
<p>These terms may change. The date at the top shows when they were last updated.</p>
"""


def page(kind: str) -> str:
    if kind == "privacy":
        return _PAGE.format(title="Privacy policy", studio=html.escape(STUDIO), updated=UPDATED,
                            contact=html.escape(CONTACT), body=PRIVACY_BODY.format(studio=html.escape(STUDIO),
                                                                                    contact=html.escape(CONTACT)))
    return _PAGE.format(title="Terms of service", studio=html.escape(STUDIO), updated=UPDATED,
                        contact=html.escape(CONTACT), body=TERMS_BODY.format(studio=html.escape(STUDIO)))
