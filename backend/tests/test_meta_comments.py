import httpx
import pytest

from social_app.meta import MetaClient, MetaError

# Bodies are hand-written from the documented Instagram Login comment shapes, not recordings from a real account.

TOKEN = "IGQV-test-token"


def client_with(handler):
    return MetaClient(httpx.Client(transport=httpx.MockTransport(handler)), graph_version="v99.0", token=TOKEN,
                      ig_user_id="17841", sleep=lambda _s: None)


def test_comments_are_listed_with_their_username_and_text():
    def handler(request):
        assert request.url.host == "graph.instagram.com" and request.url.path == "/v99.0/ig-media-1/comments"
        assert request.url.params["fields"] == "id,text,username"
        return httpx.Response(200, json={"data": [
            {"id": "18001", "text": "What time is class?", "username": "sam"},
            {"id": "18002", "text": "Lovely!", "username": "lee"},
        ]})

    comments = client_with(handler).list_comments("instagram", "ig-media-1")
    assert [(c.platform_comment_id, c.author, c.text) for c in comments] == [
        ("18001", "sam", "What time is class?"), ("18002", "lee", "Lovely!")]


def test_comment_pages_are_followed_until_there_are_no_more():
    def handler(request):
        if request.url.params.get("after") == "cursor-2":
            return httpx.Response(200, json={"data": [{"id": "3", "text": "third", "username": "c"}]})
        if "page2" not in str(request.url):
            return httpx.Response(200, json={
                "data": [{"id": "1", "text": "first", "username": "a"}, {"id": "2", "text": "second", "username": "b"}],
                "paging": {"next": "https://graph.instagram.com/v99.0/ig-media-1/comments?after=cursor-2&page2=1"},
            })
        return httpx.Response(500)

    assert [c.platform_comment_id for c in client_with(handler).list_comments("instagram", "ig-media-1")] == ["1", "2", "3"]


def test_comments_without_text_are_skipped():
    def handler(request):
        return httpx.Response(200, json={"data": [{"id": "1", "username": "a"}, {"id": "2", "text": "hi", "username": "b"}]})

    assert [c.platform_comment_id for c in client_with(handler).list_comments("instagram", "m")] == ["2"]


def test_a_reply_is_posted_to_the_comment_replies_edge():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"id": "18099"})

    client_with(handler).reply("instagram", "18001", "Our class times are on the studio page.")
    assert seen["path"] == "/v99.0/18001/replies"
    assert "message=Our+class+times" in seen["body"]


def test_a_refused_reply_raises_with_the_graph_message():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "(#10) Application does not have permission"}})

    with pytest.raises(MetaError, match="does not have permission"):
        client_with(handler).reply("instagram", "18001", "hi")


def test_a_facebook_target_is_refused_without_a_request():
    def handler(request):
        raise AssertionError("no request should be made")

    with pytest.raises(MetaError):
        client_with(handler).list_comments("facebook", "x")
    with pytest.raises(MetaError):
        client_with(handler).reply("facebook", "x", "hi")


def test_triage_runs_end_to_end_through_the_meta_client(session):
    from datetime import timedelta

    from social_app.comments import run_triage
    from social_app.db import utcnow
    from social_app.models import Comment, Post, Setting

    session.add(Setting(key="reply_templates", value_json={"class_times": "See the studio page for times."}))
    session.add(Post(status="published", platforms=["instagram"], caption="x", hashtags=[], media_ids=[1],
                     platform_post_ids={"instagram": "ig-media-1"}, updated_at=utcnow() - timedelta(hours=1)))
    session.commit()
    replies = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "18001", "text": "What time is class?", "username": "sam"}]})
        replies.append(request.url.path)
        return httpx.Response(200, json={"id": "18099"})

    counts = run_triage(session, client_with(handler), utcnow(), paused=False)
    assert counts["replied"] == 1 and replies == ["/v99.0/18001/replies"]
    assert session.query(Comment).one().reply_status == "posted"
