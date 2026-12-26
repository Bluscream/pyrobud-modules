import contextlib, http.client, json

from pyrobud import command, module, util

from .util.myts import hash_password, parse_response, pick_code, session_id


class myTeamspeak(module.Module):
    name = "myTeamspeak"
    disabled = False

    db: util.db.AsyncDB

    async def on_load(self) -> None:
        self.db = self.bot.get_db("myteamspeak")

    async def _get_login(self) -> dict:
        email = await self.db.get("email", None)
        password = await self.db.get("password", None)
        if not email or not password:
            raise ValueError("myTeamspeak credentials not set. Use `.mysts_setcreds <email> <password>` to configure them.")
        return {"email": email, "password": hash_password(email, password)}

    @command.desc("Set myTeamspeak login credentials (stored in bot DB, not in code)")
    @command.usage("<email> <password>", optional=False)
    async def cmd_mysts_setcreds(self, ctx: command.Context) -> str:
        parts = ctx.input.strip().split(None, 1)
        if len(parts) != 2:
            return "Usage: `.mysts_setcreds <email> <password>`"
        email, password = parts
        await self.db.put("email", email)
        await self.db.put("password", password)
        return f"✅ Credentials saved for `{email}`."

    @command.desc("Show the currently configured myTeamspeak email (password hidden)")
    async def cmd_mysts_creds(self, ctx: command.Context) -> str:
        email = await self.db.get("email", None)
        if not email:
            return "No credentials set. Use `.mysts_setcreds <email> <password>`."
        return f"Configured email: `{email}` (password hidden)"

    def redeem_ts_badge(self, code: str, login: dict) -> tuple[int, dict]:
        """Log in and redeem; blocks, so call it through util.run_sync."""
        with contextlib.closing(http.client.HTTPSConnection('www.myteamspeak.com', timeout=15)) as conn:
            return self._redeem(conn, code, login)

    def _redeem(self, conn: http.client.HTTPSConnection, code: str, login: dict) -> tuple[int, dict]:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0',
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': '',
            'Content-Type': 'application/json',
            'Origin': 'https://www.myteamspeak.com',
            'DNT': '1',
            'Sec-GPC': '1',
            'Connection': 'keep-alive',
            'Referer': 'https://www.myteamspeak.com/api/login',
            'Sec-Fetch-Dest': 'empty',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Site': 'same-origin',
            'Pragma': 'no-cache',
            'Cache-Control': 'no-cache',
            'TE': 'trailers',
        }

        conn.request('POST', '/api/login', json.dumps(login), headers)
        response = conn.getresponse()
        # Never log this response: it holds the session and the account's encryption key.
        sessionId = session_id(parse_response(response.status, response.read()))

        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0',
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': '',
            'Authorization': f'Bearer {sessionId}',
            'Content-type': 'application/json',
            'Content-Length': '0',
            'Origin': 'https://www.myteamspeak.com',
            'DNT': '1',
            'Sec-GPC': '1',
            'Connection': 'keep-alive',
            'Referer': f'https://www.myteamspeak.com/api/badges/{code}',
            'Sec-Fetch-Dest': 'empty',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Site': 'same-origin',
            'Priority': 'u=0',
            'Pragma': 'no-cache',
            'Cache-Control': 'no-cache',
        }
        conn.request('POST', f"/api/badges/{code}", headers=headers)
        response = conn.getresponse()
        return response.status, parse_response(response.status, response.read())

    @command.desc("Redeem myts badge")
    @command.alias("tsredeem")
    @command.usage("code", optional=False, reply=True)
    async def cmd_redeem(self, ctx: command.Context) -> str:
        status = None
        data = {}
        code = None
        try:
            await ctx.respond("Processing...")
            if not ctx.input: return "No input provided :("
            code = pick_code(ctx.plain_input)
            login = await self._get_login()
            status, data = await util.run_sync(self.redeem_ts_badge, code, login)
            if data.get('code', status) != 200:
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
