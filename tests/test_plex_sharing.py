"""Revoking a Plex share.

Written against the shapes plexapi 4.16 actually uses, because the first
attempt assumed a MyPlexServerShare.delete() that does not exist, and the
fallback used updateFriend(sections=[]), which silently does nothing.
"""
from __future__ import annotations

import pytest

from plexcleaner.clients import ClientError, PlexClient


class FakeSection:
    def __init__(self, title, shared=True):
        self.title, self.shared = title, shared


class FakeShare:
    """Mirrors MyPlexServerShare: sections(), but deliberately NO delete()."""

    def __init__(self, machine_id, sections, share_id="s1"):
        self.machineIdentifier = machine_id
        self.id = share_id
        self._sections = sections

    def sections(self):
        return self._sections


class FakeUser:
    def __init__(self, name, servers):
        self.username = self.title = name
        self.id = 42
        self.home = False
        self.servers = servers


class FakeAccount:
    def __init__(self, user, *, revoke_works=True):
        self._user = user
        self.revoke_works = revoke_works
        self.calls: list[dict] = []

    def user(self, _name):
        return self._user

    def users(self):
        return [self._user]

    def updateFriend(self, user, server, sections=None, removeSections=False, **kw):
        self.calls.append({"server": server, "sections": sections,
                           "removeSections": removeSections})
        # plexapi only revokes when section ids resolve; an empty list no-ops.
        if self.revoke_works and sections and removeSections:
            user.servers = [s for s in user.servers
                            if str(s.machineIdentifier) != str(server)]


def client_with(account, machine_id="m1") -> PlexClient:
    c = PlexClient("http://plex:32400", "tok")
    c._account = account
    c._machine_id = machine_id
    return c


class TestUnshare:
    def test_revokes_by_naming_the_shared_sections(self):
        """Passing sections=[] would silently do nothing, so they must be named."""
        share = FakeShare("m1", [FakeSection("Movies"), FakeSection("TV Shows")])
        account = FakeAccount(FakeUser("kirksmith", [share]))
        result = client_with(account).unshare("kirksmith")

        assert account.calls[0]["sections"] == ["Movies", "TV Shows"]
        assert account.calls[0]["removeSections"] is True
        assert result["sections"] == ["Movies", "TV Shows"]

    def test_does_not_call_a_delete_method_on_the_share(self):
        """Regression: MyPlexServerShare has no delete(); assuming it raised."""
        share = FakeShare("m1", [FakeSection("Movies")])
        assert not hasattr(share, "delete")
        client_with(FakeAccount(FakeUser("kirksmith", [share]))).unshare("kirksmith")

    def test_a_silent_no_op_is_caught_rather_than_reported_as_success(self):
        """updateFriend can return without raising and change nothing."""
        share = FakeShare("m1", [FakeSection("Movies")])
        account = FakeAccount(FakeUser("kirksmith", [share]), revoke_works=False)
        with pytest.raises(ClientError, match="still reports"):
            client_with(account).unshare("kirksmith")

    def test_user_with_no_share_here_is_a_no_op_not_an_error(self):
        account = FakeAccount(FakeUser("kirksmith", [FakeShare("other-server", [])]))
        result = client_with(account).unshare("kirksmith")
        assert "no share on this server" in result["note"]
        assert account.calls == []

    def test_share_with_no_sections_does_not_call_update(self):
        account = FakeAccount(FakeUser("kirksmith", [FakeShare("m1", [])]))
        result = client_with(account).unshare("kirksmith")
        assert "no libraries were shared" in result["note"]
        assert account.calls == []

    def test_an_unresolvable_user_names_who_plex_does_know(self):
        class NotFound(Exception):
            pass

        class Account(FakeAccount):
            def user(self, name):
                raise NotFound(f"Unable to find user {name}")

        account = Account(FakeUser("calicosmitty", []))
        with pytest.raises(ClientError) as exc:
            client_with(account).unshare("kirksmith")
        assert "calicosmitty" in str(exc.value)

    def test_plexapi_errors_become_client_errors(self):
        """So a step failure is recorded, never a 500."""
        class Boom(FakeAccount):
            def updateFriend(self, *a, **kw):
                raise RuntimeError("plex.tv said no")

        account = Boom(FakeUser("kirksmith", [FakeShare("m1", [FakeSection("Movies")])]))
        with pytest.raises(ClientError, match="refused to revoke"):
            client_with(account).unshare("kirksmith")

    def test_unreadable_sections_are_reported_clearly(self):
        class BadShare(FakeShare):
            def sections(self):
                raise RuntimeError("plex.tv timed out")

        account = FakeAccount(FakeUser("kirksmith", [BadShare("m1", [])]))
        with pytest.raises(ClientError, match="could not read the libraries"):
            client_with(account).unshare("kirksmith")

    def test_unverifiable_revoke_says_so_instead_of_claiming_success(self):
        """If plex.tv cannot be re-read, do not report a clean success."""
        calls = {"n": 0}

        class Flaky(FakeAccount):
            def user(self, name):
                calls["n"] += 1
                if calls["n"] > 1:          # the verification read
                    raise RuntimeError("plex.tv unreachable")
                return self._user

        account = Flaky(FakeUser("kirksmith", [FakeShare("m1", [FakeSection("Movies")])]))
        result = client_with(account).unshare("kirksmith")
        assert "could not be" in result["note"]

    def test_verification_does_not_drop_the_cached_account(self):
        """Dropping it forced a full plex.tv re-auth on every revoke."""
        share = FakeShare("m1", [FakeSection("Movies")])
        account = FakeAccount(FakeUser("kirksmith", [share]))
        client = client_with(account)
        client.unshare("kirksmith")
        assert client._account is account


class TestRemoveFriend:
    def test_removes_an_ordinary_friend(self):
        removed = []

        class Account(FakeAccount):
            def removeFriend(self, user):
                removed.append(user.username)

        account = Account(FakeUser("kirksmith", []))
        assert client_with(account).remove_friend("kirksmith")["removed_friend"] == "kirksmith"
        assert removed == ["kirksmith"]

    def test_home_users_take_the_home_path(self):
        removed = []

        class Account(FakeAccount):
            def removeHomeUser(self, user):
                removed.append(user.username)

        user = FakeUser("kid", [])
        user.home = True
        account = Account(user)
        assert "removed_home_user" in client_with(account).remove_friend("kid")
        assert removed == ["kid"]
