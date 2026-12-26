import contextlib, http.client, json
from typing import Any, Optional

import telethon as tg

from pyrobud import command, module, util

from .util.myts import (
    LoginError,
    badge_path,
    has_text_formatting,
    hash_password,
    is_mistyped_setcreds,
    parse_response,
    pick_code,
    renewal_from,
    session_id,
    split_otp,
)

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.5',
    'Accept-Encoding': '',
    'Content-Type': 'application/json',
    'Origin': 'https://www.myteamspeak.com',
    'DNT': '1',
    'Sec-GPC': '1',
    'Connection': 'keep-alive',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-origin',
    'Pragma': 'no-cache',
    'Cache-Control': 'no-cache',
}
SETCREDS_USAGE = "`.mysts_setcreds <email> <password>` in Saved Messages"


class myTeamspeak(module.Module):
    name = "myTeamspeak"
    disabled = False

    db: util.db.AsyncDB

    async def on_load(self) -> None:
        self.db = self.bot.get_db("myteamspeak")
        await self._drop_plain_password()

    async def _drop_plain_password(self) -> None:
        """Replace a password saved by an older version with its hash."""
        password = await self.db.get("password", None)
        if password is None:
            return
        email = await self.db.get("email", None)
        if email and password:
            await self.db.put("hash", hash_password(email, password))
        # LevelDB keeps deleted values on disk until a compaction merges the deletion into the
        # file holding the value, so write the value out first. Without an explicit range,
        # plyvel only flushes memory and merges nothing.
        root = self.bot._db._db
        if root is not None:
            await util.run_sync(root.compact_range, start=b"\x00", stop=b"\xff")
        await self.db.delete("password")
        if root is not None:
            await util.run_sync(root.compact_range, start=b"\x00", stop=b"\xff")
        self.log.info("Replaced the stored password with its hash")

    async def _get_login(self, otp: Optional[str]) -> dict[str, Any]:
        email = await self.db.get("email", None)
        password = await self.db.get("hash", None)
        if not email or not password:
            raise ValueError(f"myTeamspeak credentials not set. Use {SETCREDS_USAGE}.")
        login = {"email": email, "password": password}
        if otp:
            login["otp"] = otp
        else:
            login.update(await self.db.get("renewal", None) or {})
        return login

    async def _login(self, code: str, otp: Optional[str]) -> dict[str, Any]:
        """Log in and return the response. Never log it: it holds the session and the account's encryption key."""
        login = await self._get_login(otp)
        status, response = await util.run_sync(self._post, '/api/login', body=login)
        try:
            session_id(response)
        except LoginError as ex:
            # A rejected renewal token is useless; without it the site asks for a new code.
            await self.db.delete("renewal")
            if ex.needs_otp or "otpRenewalToken" in login:
                raise ValueError(f"myTeamspeak needs a 2FA code. Send `.redeem {code} <6-digit code>`.") from ex
            raise
        renewal = renewal_from(response)
        if renewal:
            await self.db.put("renewal", renewal)
        return response

    def _post(self, path: str, session: Optional[str] = None, body: Optional[dict] = None) -> tuple[int, dict[str, Any]]:
        """Send one API request; blocks, so call it through util.run_sync."""
        headers = {**HEADERS, 'Referer': f'https://www.myteamspeak.com{path}'}
        if session:
            headers['Authorization'] = f'Bearer {session}'
        with contextlib.closing(http.client.HTTPSConnection('www.myteamspeak.com', timeout=15)) as conn:
            conn.request('POST', path, None if body is None else json.dumps(body), headers)
            response = conn.getresponse()
            return response.status, parse_response(response.status, response.read())

    async def on_message(self, event: tg.events.NewMessage.Event) -> None:
        """Delete a mistyped setcreds command, which would leave the password in the chat."""
        if event.out and is_mistyped_setcreds(event.raw_text, self.bot.prefix, self.bot.commands):
            await event.delete()
            await self._notify(f"I deleted a mistyped command because it seemed to contain your password. Use {SETCREDS_USAGE}.")

    async def _notify(self, text: str) -> None:
        await self.bot.client.send_message("me", text)

    @command.desc("Set myTeamspeak login credentials (Saved Messages only, stores just the password hash)")
    @command.alias("myts_setcreds")
    @command.usage("<email> <password>", optional=False)
    async def cmd_mysts_setcreds(self, ctx: command.Context) -> None:
        await ctx.msg.delete()
        if ctx.msg.chat_id != self.bot.uid:
            await self._notify(f"Credentials not saved: others in that chat may have seen your password, so consider changing it. Use {SETCREDS_USAGE}.")
            return
        parts = ctx.plain_input.strip().split(None, 1)
        if len(parts) != 2:
            await self._notify(f"Usage: {SETCREDS_USAGE}")
            return
        if has_text_formatting(ctx.msg.entities):
            await self._notify("Credentials not saved: Telegram turned part of the password into formatting. Put `backticks` around the password.")
            return
        email, password = parts
        await self.db.put("email", email)
        await self.db.put("hash", hash_password(email, password))
        await self.db.delete("renewal")
        await self._notify(f"✅ Credentials saved for `{email}`.")

    @command.desc("Show the currently configured myTeamspeak email (password hidden)")
    @command.alias("myts_creds")
    async def cmd_mysts_creds(self, ctx: command.Context) -> str:
        email = await self.db.get("email", None)
        if not email:
            return f"No credentials set. Use {SETCREDS_USAGE}."
        return f"Configured email: `{email}` (password hidden)"

    @command.desc("Redeem myts badge")
    @command.alias("tsredeem")
    @command.usage("<code> [2FA code]", optional=False, reply=True)
    async def cmd_redeem(self, ctx: command.Context) -> str:
        status = None
        data = {}
        code = None
        try:
            await ctx.respond("Processing...")
            text, otp = split_otp(ctx.plain_input)
            code = pick_code(text)
            login = await self._login(code, otp)
            status, data = await util.run_sync(self._post, badge_path(login, code), session=session_id(login))
            if data.get('error') == "ERROR_BADGE_ALREADY_PRESENT":
                return f"You already have the badge from `{code}`. If TeamSpeak doesn't show it, restart the client."
            if data.get('code', status) not in (200, 204):
                raise Exception("")
            return f"Successfully redeemed `{code}`: {data.get('message') or 'OK'}"
        except ValueError as ex:
            return str(ex)
        except Exception as ex:
            msg = f"Failed to redeem `{code}`\n\n``` {getattr(ex, 'message', str(ex))}"
            if status is not None: msg += f" {status}"
            for k in ['message', 'error']:
                if k in data: msg += f" - {data[k]} "
            return f"{msg}\n```"
