# -*- coding: utf-8 -*-
"""ZTWEET Python SDK — single-file client for the ZTWEET PHP API.

The SDK declares 110 unique action names (132 aliases) from its action map.
Actual availability depends on the PHP backend deployment and permissions.

Install dependency: pip install requests
Usage:
    from ztweet import ZTweet
    api = ZTweet('https://ztweet.ir')
    api.auth.send_code('you@example.com', purpose='login')
    api.auth.verify_code('you@example.com', '123456', purpose='login')
    # The current server verifies the login OTP but does NOT issue a session from it.
    # Complete sign-in with the site's implemented email/password login:
    api.auth.login('you@example.com', 'your-password')
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional, Union
from urllib.parse import urljoin

try:
    import requests
except ImportError as exc:  # pragma: no cover
    raise ImportError("ZTWEET requires requests. Install it with: pip install requests") from exc

__version__ = "1.1.0"
__all__ = ["ZTWEET", "ZTWeet", "ZTWEETError", "ZTWEETHTTPError", "ZTWEETAuthError", "ZTWEETPermissionError"]


class ZTWEETError(Exception):
    """Base SDK exception."""


class ZTWEETHTTPError(ZTWEETError):
    def __init__(self, message: str, status_code: int = 0, payload: Any = None):
        super().__init__(message)
        self.status_code, self.payload = status_code, payload


class ZTWEETAuthError(ZTWEETHTTPError):
    """Authentication/session error (HTTP 401)."""


class ZTWEETPermissionError(ZTWEETHTTPError):
    """Permission error (HTTP 403)."""


class _Namespace:
    def __init__(self, client: "ZTWEET", actions: Dict[str, str]):
        self._client, self._actions = client, actions

    def __getattr__(self, name: str):
        action = self._actions.get(name) or self._actions.get(name.lower())
        if not action:
            raise AttributeError(f"{type(self).__name__} has no method {name!r}")
        def invoke(**kwargs):
            return self._client.request(action, **kwargs)
        invoke.__name__ = name
        invoke.__doc__ = f"Call ZTWEET API action `{action}`. Keyword arguments are passed to the server."
        return invoke


class ZTWEET:
    """Complete client wrapper for actions currently implemented by the ZTWEET backend.

    This SDK calls the site's real PHP endpoints. It does not automate HTML buttons
    or bypass server permissions. Features absent from the backend cannot be added
    by a Python client alone.
    """
    DEFAULT_BASE_URL = "https://ztweet.ir"
    ENDPOINTS = {
        "all": "/api.php",
        "posts": "/api_post.php",
        "profile": "/api_profile.php",
        "messages": "/api_messages.php",
        "bookmarks": "/api_bookmarks.php",
        "post_detail": "/api_post_detail.php",
        "settings": "/api_settings.php",
        "verify": "/api_verify.php",
        "admin": "/admin_api.php",
    }

    # Public backend action inventory, grouped into convenient Python namespaces.
    GROUPS = {
        "auth": {
            "send_code":"send_otp", "send_otp":"send_otp", "verify_code":"verify_otp", "verify_otp":"verify_otp",
            "register":"register", "login":"login", "refresh":"refresh_token", "refresh_token":"refresh_token",
            "check":"check_auth", "check_auth":"check_auth", "logout":"logout",
            "forgot_password_send":"forgot_password_send", "forgot_password_verify":"forgot_password_verify",
            "forgot_password_reset":"forgot_password_reset",
        },
        "account": {
            "me":"check_auth", "check_auth":"check_auth", "change_password":"change_password", "delete":"delete_account",
            "delete_account":"delete_account", "devices":"get_active_devices", "get_active_devices":"get_active_devices",
            "revoke_session":"revoke_session", "revoke_other_sessions":"revoke_all_other_sessions",
            "revoke_all_other_sessions":"revoke_all_other_sessions", "change_email_send_code":"send_email_otp",
            "change_email_verify_code":"verify_email_otp", "change_username":"change_username",
            "check_username":"check_username", "support":"get_support_user",
        },
        "users": {
            "follow":"follow_user", "unfollow":"unfollow_user", "followers":"get_followers", "following":"get_following",
            "block":"block_user", "unblock":"unblock_user", "mute":"mute_user", "unmute":"unmute_user",
            "block_status":"get_block_status", "suggested":"suggested_users", "report":"report_user",
        },
        "posts": {
            "create":"create_tweet", "create_tweet":"create_tweet", "edit":"edit_tweet", "edit_tweet":"edit_tweet",
            "delete":"delete_tweet", "delete_tweet":"delete_tweet", "like":"like_tweet", "unlike":"unlike_tweet",
            "repost":"retweet", "retweet":"retweet", "unrepost":"unretweet", "unretweet":"unretweet",
            "bookmark":"bookmark", "unbookmark":"unbookmark", "pin":"pin_tweet", "unpin":"unpin_tweet",
            "view":"view_tweet", "timeline":"get_for_you_timeline", "for_you":"get_for_you_timeline",
            "following_timeline":"get_following_timeline", "new":"check_new_posts", "check_new":"check_new_posts",
            "detail":"get_post_detail", "quote":"quote", "vote":"vote_poll", "vote_poll":"vote_poll",
            "report":"report_tweet",
        },
        "comments": {"add":"add_comment", "delete":"delete_comment", "delete_reply":"delete_reply", "like":"like_comment", "unlike":"unlike_comment"},
        "messages": {
            "create_conversation":"create_conversation", "conversations":"get_conversations", "list":"get_conversations",
            "get":"get_messages", "send":"send_message", "edit":"edit_message", "delete":"delete_message",
            "pin":"pin_message", "unpin":"unpin_message", "unread_count":"get_unread_count",
        },
        "notifications": {"list":"get_notifications", "count":"notification_count", "unread_count":"notification_count",
            "read":"mark_notification_read", "read_all":"mark_all_notifications_read"},
        "search": {"all":"search", "quick":"quick_search", "users":"search_users", "hashtags":"search_hashtags",
            "trending":"trending_hashtags", "save_history":"save_search_history"},
        "bookmarks": {"list":"get_bookmarks", "add":"bookmark", "remove":"unbookmark"},
        "profile": {"header":"get_profile_header", "posts":"get_user_posts", "replies":"get_user_replies",
            "likes":"get_user_likes", "skills":"get_user_skills", "projects":"get_user_projects", "update":"update_profile"},
        "media": {"upload":"upload_media"},
        "polls": {"vote":"vote_poll"},
        "premium": {"status":"get_premium_status", "request":"request_premium", "emojis":"get_premium_emojis",
            "create_api_token":"create_premium_api_token", "revoke_api_token":"revoke_premium_api_token"},
        "verification": {"submit":"submit_verification_request"},
        "admin": {
            "dashboard":"admin_dashboard", "users":"admin_users", "toggle_user":"admin_toggle_user",
            "toggle_verified":"admin_toggle_verified", "change_username":"admin_change_username",
            "change_email":"admin_change_email", "suspend_user":"admin_suspend_user", "restore_user":"admin_restore_user",
            "delete_user":"admin_delete_user", "clear_profile_media":"admin_clear_profile_media",
            "restore_profile_media":"admin_restore_profile_media", "delete_user_posts":"admin_delete_user_posts",
            "reports":"admin_reports", "resolve_report":"admin_resolve_report", "delete_post":"admin_delete_post",
            "logs":"admin_get_logs", "set_premium":"admin_set_premium", "premium_requests":"admin_premium_requests",
            "review_premium_request":"admin_review_premium_request", "add_premium_emoji":"admin_add_premium_emoji",
            "toggle_premium_emoji":"admin_toggle_premium_emoji",
        },
    }

    def __init__(self, base_url: str = DEFAULT_BASE_URL, *, timeout: float = 30,
                 access_token: Optional[str] = None, refresh_token: Optional[str] = None,
                 auto_refresh: bool = True, user_agent: str = "ZTWEET-Python-SDK/1.1.0",
                 session: Optional[requests.Session] = None):
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout, self.auto_refresh = timeout, auto_refresh
        self.access_token, self.refresh_token = access_token, refresh_token
        self.user: Optional[dict] = None
        self.http = session or requests.Session()
        self.http.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
        for name, actions in self.GROUPS.items():
            setattr(self, name, _Namespace(self, actions))
        # Every namespace is available as client.<section>.<method>().

    def _url(self, endpoint: str) -> str:
        return urljoin(self.base_url, endpoint.lstrip("/"))

    def _endpoint_for(self, action: str) -> str:
        if action.startswith("admin_"):
            return self.ENDPOINTS["admin"]
        if action == "get_post_detail":
            return self.ENDPOINTS["post_detail"]
        if action == "get_bookmarks":
            return self.ENDPOINTS["bookmarks"]
        if action in {"get_for_you_timeline", "get_following_timeline", "check_new_posts", "create_tweet", "edit_tweet", "edit",
                      "delete_tweet", "like_tweet", "unlike_tweet", "bookmark", "unbookmark", "retweet", "unretweet",
                      "pin_tweet", "unpin_tweet", "view_tweet", "record_dwell", "vote_poll",
                      "add_comment", "delete_comment", "delete_reply", "like_comment", "unlike_comment", "suggested_users",
                      "trending_hashtags", "search_hashtags", "quick_search", "search_users", "search", "save_search_history",
                      "report_tweet", "quote", "upload_media"}:
            return self.ENDPOINTS["posts"]
        if action in {"get_profile_header", "get_user_posts", "get_user_replies", "get_user_likes", "get_user_skills", "get_user_projects",
                      "check_username", "change_username", "update_profile", "follow_user", "unfollow_user", "mute_user", "mute",
                      "unmute_user", "report_user", "copy_profile", "copy", "share", "get_followers", "get_following", "block_user",
                      "unblock_user", "get_block_status"}:
            return self.ENDPOINTS["profile"]
        if action in {"create_conversation", "get_conversations", "get_messages", "send_message", "edit_message", "delete_message",
                      "pin_message", "unpin_message", "get_unread_count"}:
            return self.ENDPOINTS["messages"]
        if action in {"change_password", "delete_account", "get_active_devices", "revoke_session", "revoke_all_other_sessions",
                      "send_email_otp", "verify_email_otp"}:
            return self.ENDPOINTS["settings"]
        if action == "submit_verification_request":
            return self.ENDPOINTS["verify"]
        return self.ENDPOINTS["all"]

    def request(self, action: str, *, endpoint: Optional[str] = None, files: Optional[dict] = None, **data) -> dict:
        """Call a real ZTWEET action. Extra keyword arguments become JSON fields."""
        if not action:
            raise ValueError("action is required")
        url = self._url(endpoint or self._endpoint_for(action))
        headers = {}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        try:
            if files:
                response = self.http.post(url, data={"action": action, **data}, files=files,
                                          headers=headers, timeout=self.timeout)
            else:
                response = self.http.post(url, json={"action": action, **data},
                                          headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise ZTWEETHTTPError(f"Network error: {exc}") from exc
        try:
            payload = response.json()
        except ValueError:
            raise ZTWEETHTTPError("Server returned a non-JSON response", response.status_code, response.text[:1000])
        if response.status_code == 401 and self.auto_refresh and self.refresh_token and action != "refresh_token":
            try:
                self.refresh()
                headers["Authorization"] = f"Bearer {self.access_token}"
                if files:
                    response = self.http.post(url, data={"action": action, **data}, files=files, headers=headers, timeout=self.timeout)
                else:
                    response = self.http.post(url, json={"action": action, **data}, headers=headers, timeout=self.timeout)
                payload = response.json()
            except Exception:
                self.access_token = None
                raise
        if not response.ok or not isinstance(payload, dict) or payload.get("success") is False:
            message = payload.get("error", "ZTWEET API request failed") if isinstance(payload, dict) else "ZTWEET API request failed"
            cls = ZTWEETAuthError if response.status_code == 401 else ZTWEETPermissionError if response.status_code == 403 else ZTWEETHTTPError
            raise cls(message, response.status_code, payload)
        result = payload.get("data", payload)
        return result if isinstance(result, dict) else {"result": result}

    def send_login_code(self, email: str) -> dict:
        """Send the backend's email OTP for purpose='login'."""
        return self.request("send_otp", email=email, purpose="login")

    def verify_login_code(self, email: str, code: str, token: str) -> dict:
        """Verify email OTP. Current backend only verifies it; it does not create a login session."""
        return self.request("verify_otp", email=email, purpose="login", code=code, token=token)

    def login(self, email: str, password: str) -> dict:
        """Sign in using the email/password login action implemented by the current site."""
        result = self.request("login", email=email, password=password)
        self._store_auth(result)
        return result

    def register(self, email: str, code: str, otp_token: str, username: str,
                 display_name: str, password: str) -> dict:
        """Register after email OTP verification; backend requires both OTP token and code."""
        result = self.request("register", email=email, code=code, token=otp_token,
                              username=username, display_name=display_name, password=password)
        self._store_auth(result)
        return result

    def send_registration_code(self, email: str) -> dict:
        return self.request("send_otp", email=email, purpose="register")

    def verify_registration_code(self, email: str, code: str, token: str) -> dict:
        return self.request("verify_otp", email=email, purpose="register", code=code, token=token)

    def _store_auth(self, result: dict) -> None:
        self.access_token = result.get("access_token", self.access_token)
        self.refresh_token = result.get("refresh_token", self.refresh_token)
        self.user = result.get("user", self.user)

    def refresh(self) -> dict:
        if not self.refresh_token:
            raise ZTWEETAuthError("No refresh token is available", 401)
        result = self.request("refresh_token", refresh_token=self.refresh_token)
        self._store_auth(result)
        return result

    def logout(self) -> dict:
        result = self.request("logout")
        self.access_token = self.refresh_token = None
        self.user = None
        return result

    def upload(self, file_path: Union[str, os.PathLike], *, field_name: str = "file", **data) -> dict:
        """Upload a media file using the site's multipart upload action."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(path)
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with path.open("rb") as stream:
            return self.request("upload_media", files={field_name: (path.name, stream, mime)}, **data)

    def raw(self, action: str, **data) -> dict:
        """Low-level escape hatch for any backend action not wrapped above."""
        return self.request(action, **data)

    @classmethod
    def list_methods(cls) -> dict:
        """Return all namespace methods and their backend action names."""
        return {section: dict(actions) for section, actions in cls.GROUPS.items()}

    @classmethod
    def action_names(cls) -> list:
        """Return unique backend action names declared by this SDK."""
        return sorted({action for actions in cls.GROUPS.values() for action in actions.values()})

    @classmethod
    def method_count(cls) -> dict:
        """Return alias count, unique action count, and namespace count."""
        aliases = sum(len(actions) for actions in cls.GROUPS.values())
        unique = len({action for actions in cls.GROUPS.values() for action in actions.values()})
        return {"namespaces": len(cls.GROUPS), "method_names": aliases, "unique_actions": unique}

    def call(self, action: str, **data) -> dict:
        """Call any backend action by its exact action name."""
        return self.request(action, **data)

    def set_base_url(self, base_url: str) -> None:
        """Change the API server address."""
        self.base_url = base_url.rstrip("/") + "/"

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self.http.close()

    def set_tokens(self, access_token: str, refresh_token: Optional[str] = None) -> None:
        self.access_token, self.refresh_token = access_token, refresh_token

    def is_authenticated(self) -> bool:
        return bool(self.access_token)

    def save_session(self, path: Union[str, os.PathLike] = ".ztweet_session.json") -> None:
        """Save tokens locally. Protect this file; it grants access to the account."""
        Path(path).write_text(json.dumps({"access_token": self.access_token, "refresh_token": self.refresh_token}, ensure_ascii=False), encoding="utf-8")
        try: os.chmod(path, 0o600)
        except OSError: pass

    def load_session(self, path: Union[str, os.PathLike] = ".ztweet_session.json") -> None:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.set_tokens(data.get("access_token", ""), data.get("refresh_token"))

    def __repr__(self) -> str:
        return f"ZTWEET(base_url={self.base_url!r}, authenticated={self.is_authenticated()})"


# Common spelling aliases.
ZTWeet = ZTWEET
