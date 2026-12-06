from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.auth.models import Account, AuthSession
from app.modules.auth.schemas import AccountRead, Principal, Role
from app.modules.auth.security import hash_password, verify_password, issue_token, decode_token, InvalidToken, validate_secret
from app.modules.players.service import create_player_in_transaction, get_player, UsernameTaken


class AccountConflict(Exception):
    pass


class BadCredentials(Exception):
    pass


def signing_secret() -> str:
    secret = get_settings().auth_jwt_secret
    return validate_secret(secret.get_secret_value() if secret else None)


async def create_account(session: AsyncSession, username: str, password: str, *, player_id: UUID | None = None, role: Role = "player") -> AccountRead:
    digest = await run_in_threadpool(hash_password, password)
    async with session.begin():
        if player_id is None:
            try:
                player = await create_player_in_transaction(session, username)
            except UsernameTaken:
                raise AccountConflict("Username or player already exists") from None
            player_id = player.id
        elif await get_player(session, player_id) is None:
            raise AccountConflict("Player does not exist")
        account = (await session.execute(
            insert(Account).values(id=uuid4(), username=username, password_hash=digest, role=role, player_id=player_id)
            .on_conflict_do_nothing().returning(Account)
        )).scalar_one_or_none()
        if account is None:
            raise AccountConflict("Username or player already has an account")
        return AccountRead.model_validate(account)


async def login(session: AsyncSession, username: str, password: str) -> tuple[AccountRead, str, int]:
    # Session transaction closes before expensive password verification.
    async with session.begin():
        account = (await session.scalars(select(Account).where(Account.username == username))).one_or_none()
        account_id = account.id if account else None
        digest = account.password_hash if account and account.active else None

    if not await run_in_threadpool(verify_password, password, digest):
        raise BadCredentials()
    async with session.begin():
        account = (await session.scalars(select(Account).where(Account.id == account_id, Account.active.is_(True)).with_for_update().execution_options(populate_existing=True))).one_or_none()
        if account is None or account.password_hash != digest:
            raise BadCredentials()
        now = datetime.now(timezone.utc)
        expires = now + timedelta(minutes=get_settings().auth_session_minutes)
        # Prune only expired sessions belonging to this account.
        from sqlalchemy import delete
        await session.execute(delete(AuthSession).where(AuthSession.account_id == account.id, AuthSession.expires_at <= now))
        auth_session = AuthSession(id=uuid4(), account_id=account.id, created_at=now, expires_at=expires)
        session.add(auth_session)
        await session.flush()
        token = issue_token(account.id, auth_session.id, signing_secret(), now, expires)
        return AccountRead.model_validate(account), token, get_settings().auth_session_minutes * 60


async def authenticate(session: AsyncSession, token: str) -> Principal:
    account_id, session_id = decode_token(token, signing_secret())
    account = (await session.scalars(
        select(Account).join(AuthSession, AuthSession.account_id == Account.id)
        .where(Account.id == account_id, Account.active.is_(True), AuthSession.id == session_id,
               AuthSession.revoked_at.is_(None), AuthSession.expires_at > func.now())
    )).one_or_none()
    if account is None:
        raise InvalidToken()
    return Principal(**AccountRead.model_validate(account).model_dump(), session_id=session_id)


async def revoke(session: AsyncSession, principal: Principal) -> None:
    async with session.begin():
        await session.execute(update(AuthSession).where(AuthSession.id == principal.session_id, AuthSession.account_id == principal.id)
                              .values(revoked_at=func.now()))
