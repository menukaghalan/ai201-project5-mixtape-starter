# AI Usage

I used Codex to help orient through the inherited codebase, summarize the roles of the model, route, service, seed, and test files, and trace each issue from the route layer into the service layer. The AI was most useful for keeping the navigation structured: reading the README first, then models, then routes, then services and tests. I verified the explanations against the source code before changing anything, especially for boundary logic like streak dates and feed recency.

# Codebase Map

`app.py` creates the Flask app, configures SQLAlchemy, registers the four route blueprints, and creates database tables inside the app context.

`models.py` defines the data model: `User`, `Song`, `Tag`, `ListeningEvent`, `Rating`, `Playlist`, and `Notification`, plus association tables for friendships, song tags, and playlist entries. Users can share songs, rate songs, listen to songs, create playlists, receive notifications, and have many-to-many friendships.

The `routes/` package handles HTTP concerns. `routes/songs.py` exposes search, song detail, rating, and listening endpoints. `routes/playlists.py` exposes playlist creation, retrieval, song listing, and song adding. `routes/users.py` exposes user profile, streak, notification listing, and mark-read endpoints. `routes/feed.py` exposes listening-now and activity feed endpoints.

The `services/` package contains the business logic. `streak_service.py` records listening events and updates daily streaks. `feed_service.py` builds friend listening feeds from `ListeningEvent` rows. `search_service.py` searches songs and returns serialized song dictionaries. `notification_service.py` creates notifications and handles rating/playlist interactions. `playlist_service.py` creates playlists and reads ordered playlist songs.

Data flow example, rating a song: `POST /songs/<song_id>/rate` in `routes/songs.py` parses `user_id` and `score`, then calls `notification_service.rate_song()`. The service validates the score, loads the `Song` and `User`, creates or updates the `Rating`, commits it, and after the notification fix also creates a `Notification` for the original sharer when someone else rates their song.

Pattern noticed: routes do validation and response formatting, while services own database reads/writes and business rules. Tests are service-level and create isolated in-memory SQLite apps.

# Root Cause Analysis

## Issue #1: My listening streak keeps resetting

How I reproduced it: I used the existing `tests/test_streaks.py::test_streak_increments_on_sunday` scenario: create a user, call `update_listening_streak()` for Saturday, then call it again for the next day, Sunday. The expected streak is 2, but the starter logic would reset it to 1 because Sunday was excluded from the consecutive-day branch.

How I found the root cause: I traced `POST /songs/<song_id>/listen` in `routes/songs.py` to `record_listening_event()` and then to `update_listening_streak()` in `services/streak_service.py`. The decisive line was the condition `days_since_last == 1 and today.weekday() != 6`, which treats Sunday differently even when it is exactly one day after the previous listen.

The root cause: The streak rules say a streak increments on consecutive calendar days, but the code added an extra `today.weekday() != 6` condition. Python `weekday()` returns `6` for Sunday, so listening on Saturday and then Sunday matched `days_since_last == 1` but failed the weekday check and fell into the reset branch.

Your fix and side-effect check: I changed the condition to increment for any `days_since_last == 1`. This keeps same-day listens unchanged, still resets after skipped days, and now treats Saturday-to-Sunday the same as every other consecutive-day pair.
