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

## Issue #2: Friends Listening Now shows people from yesterday

How I reproduced it: I created the service-level scenario from the seed data comments: one friend listened 10 minutes ago and another listened 2 hours ago. Calling `get_friends_listening_now()` should include only the recent friend, but the starter code used a 24-hour cutoff, so the older event was still eligible.

How I found the root cause: I traced `GET /feed/<user_id>/listening-now` in `routes/feed.py` to `get_friends_listening_now()` in `services/feed_service.py`. The query filters `ListeningEvent.listened_at >= cutoff`, and `cutoff` came from `RECENT_THRESHOLD = timedelta(hours=24)`.

The root cause: The listening-now feature was using a full 24-hour window. That makes an event from hours ago, or from yesterday if it is still within 24 hours, look like current listening activity.

Your fix and side-effect check: I changed `RECENT_THRESHOLD` to 30 minutes and added `tests/test_feed.py::test_listening_now_excludes_stale_friend_events`. The existing query ordering and per-friend deduplication still work; the only changed behavior is which events qualify as current.

## Issue #3: The same song keeps showing up twice in search

How I reproduced it: I used the existing `tests/test_search.py::test_search_no_duplicates_multi_tag_song` scenario. A song with three tags, such as "Crown Heights Anthem", matches the title query once as a song but has three rows in the `song_tags` join table. The expected search result should contain that song once.

How I found the root cause: I traced `GET /songs/search` in `routes/songs.py` to `search_songs()` in `services/search_service.py`. The query searched only `Song.title` and `Song.artist`, but it also performed an `outerjoin()` to `song_tags`.

The root cause: Joining `Song` to `song_tags` multiplies rows for songs with multiple tags. Since the search predicate did not use tag fields, the join added no filtering value and created duplicate result rows for multi-tag songs.

Your fix and side-effect check: I removed the unnecessary join and unused tag imports. Song dictionaries still include tags through the `Song.tags` relationship in `Song.to_dict()`, while songs with zero, one, or many tags now come from one `Song` query row each.

## Issue #4: I got notified when a friend added my song to a playlist but not when they rated it

How I reproduced it: I created a song shared by one user and rated it as a different user through `rate_song()`. A `Rating` row was created, but querying `Notification` for the sharer returned no `song_rated` notification.

How I found the root cause: I compared the two interaction paths in `services/notification_service.py`. `add_to_playlist()` validates the song, actor, and playlist, writes the playlist change, then calls `create_notification()` for the original sharer. `rate_song()` validated the song and rater and committed the rating, but then returned immediately.

The root cause: The rating path did not include the notification creation step that the playlist-add path had. This was an architectural omission in the service flow, not a route issue: `routes/songs.py` correctly calls `rate_song()`, but the service never notified the song owner.

Your fix and side-effect check: I added a `song_rated` notification after the rating commit when the rater is not the song sharer, and added `tests/test_notifications.py` coverage for both rating someone else's song and rating your own song. Existing rating creation/update behavior is unchanged.

## Issue #5: The last song in a playlist never shows up

How I reproduced it: I used the existing `tests/test_playlists.py::test_playlist_returns_all_songs` scenario. The fixture creates a playlist with five ordered songs, but `get_playlist_songs()` returned only four because the serialized list omitted the last query result.

How I found the root cause: I traced `GET /playlists/<playlist_id>/songs` in `routes/playlists.py` to `get_playlist_songs()` in `services/playlist_service.py`. The SQL query joined `Song` to `playlist_entries`, filtered by playlist ID, and ordered by `position`, which was correct. The problem was in the return line.

The root cause: The function returned `[song.to_dict() for song in songs[:-1]]`. In Python, `songs[:-1]` means every item except the final one, so the service intentionally discarded the last song after retrieving it correctly.

Your fix and side-effect check: I changed the return line to serialize `songs` instead of `songs[:-1]`. Empty playlists still return an empty list, and ordering is still controlled by `playlist_entries.position`.
