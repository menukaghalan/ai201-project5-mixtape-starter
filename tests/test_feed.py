"""
tests/test_feed.py - Mixtape

Tests for friends listening now feed logic.
"""

import pytest
from datetime import datetime, timedelta, timezone
from app import create_app, db
from models import User, Song, ListeningEvent, friendships
from services.feed_service import get_friends_listening_now


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


def test_listening_now_excludes_stale_friend_events(app):
    """Events older than the listening-now window should not appear."""
    with app.app_context():
        viewer = User(username="viewer", email="viewer@example.com")
        recent_friend = User(username="recent", email="recent@example.com")
        stale_friend = User(username="stale", email="stale@example.com")
        db.session.add_all([viewer, recent_friend, stale_friend])
        db.session.flush()

        db.session.execute(friendships.insert().values(user_id=viewer.id, friend_id=recent_friend.id))
        db.session.execute(friendships.insert().values(user_id=viewer.id, friend_id=stale_friend.id))

        recent_song = Song(title="Fresh Track", artist="Now Artist", shared_by=viewer.id)
        stale_song = Song(title="Old Track", artist="Then Artist", shared_by=viewer.id)
        db.session.add_all([recent_song, stale_song])
        db.session.flush()

        now = datetime.now(timezone.utc)
        db.session.add_all([
            ListeningEvent(
                user_id=recent_friend.id,
                song_id=recent_song.id,
                listened_at=now - timedelta(minutes=10),
            ),
            ListeningEvent(
                user_id=stale_friend.id,
                song_id=stale_song.id,
                listened_at=now - timedelta(hours=2),
            ),
        ])
        db.session.commit()

        feed = get_friends_listening_now(viewer.id)
        usernames = [item["friend"]["username"] for item in feed]

        assert usernames == ["recent"]
