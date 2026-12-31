"""The one-click change API of the Plugins page (Spec 41 section 16): ``prepare``, ``apply``, the
job, ``pin`` and what this machine offers.

``prepare`` is the dry run of the install front (``plugin_install.install(..., dry_run=True)``, the
``--dry-run`` of ``vth plugins install``): it resolves the version in the catalog, reads and checks
the folder at the release's commit (at the head of the repository for a version without one),
installs nothing, keeps the plan and answers a ``confirm_id``. ``apply`` runs that plan and nothing
else, in a background job, through the same call without ``dry_run``; the catalog must still hold
the reviewed line (without a commit: the repository must still be at the reviewed one) and the
version must still be allowed. A rollback (``use``) and a removal read no source.

**A JS plugin changes by click from the local page; a Python package, a profile or a dataset
only from a paired page** (CCR-41-11): a session that holds the UI-session grant of
``plugin_ui_session`` (a code the server showed on its own terminal, typed into the page). Any
other session is refused with ``not_ui_session`` and those kinds change from the terminal. What the
server can tell about the caller is checked in the route: the local flag, a loopback caller, no
bot environment and no presented credential, and the app's request headers.

The state lives in this process only, so a restart voids every ``confirm_id``. Every ``prepare``,
``apply`` and ``pin`` call writes one line to ``~/.vector-trading/plugins/audit.jsonl``.
"""

from __future__ import annotations

import contextlib
import secrets
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from vector_trading.errors import CancelledError, ConfigError, DataError
from vector_trading.extensions.catalog import CatalogVersion
from vector_trading.services import plugin_change_items as items
from vector_trading.services import plugin_install, plugin_lines
from vector_trading.services import plugin_review_facts as facts
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_change_rules import (
    APPLY_LIMIT,
    APPLY_WINDOW,
    CONFIRM_SECONDS,
    PIN_LIMIT,
    PIN_WINDOW,
    PREPARE_LIMIT,
    PREPARE_WINDOW,
    PYTHON_KINDS,
    TERMINAL_ONLY,
    Audit,
    Job,
    Plan,
    Refused,
    Window,
    config_refusal,
    forbid,
    git_version,
    installed,
    manifest_at,
    offered,
    plugin_id_of,
    stamp,
    widened,
)
from vector_trading.services.plugin_sources import lookup, registry, removal
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    Listing,
    PluginSource,
    StagedFolder,
)
from vector_trading.services.plugin_ui_session import UiSessions
from vector_trading.services.settings import Settings

__all__ = ["ChangeService", "Job", "Plan"]

_KEEP_JOBS = 20


class _Recorded:
    """A source whose ``stage`` notes what it read; ``pin`` makes it refuse another commit."""

    def __init__(self, inner: PluginSource, pin: tuple[str, str] | None = None) -> None:
        self._inner = inner
        self._pin = pin
        self.staged: StagedFolder | None = None
        self.files = 0
        self.size = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def stage(self, listing: Listing, version: str, into: Path) -> StagedFolder:
        folder = self._inner.stage(listing, version, into)
        if self._pin is not None and (folder.revision, folder.content_id) != self._pin:
            raise ConfigError(
                f"the repository moved to {folder.revision} after the review of {self._pin[0]}; "
                "nothing was changed: review it again"
            )
        self.staged = folder
        found = [path for path in folder.path.rglob("*") if path.is_file()]
        self.files, self.size = len(found), sum(path.stat().st_size for path in found)
        return folder


def _spawn(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="vt-plugin-change", daemon=True).start()


class ChangeService:
    """The plans, jobs, sessions and limits of one server process (a restart voids them)."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        spawn: Callable[[Callable[[], None]], None] = _spawn,
        audit: Audit | None = None,
        sources: Callable[[], Sequence[PluginSource]] | None = None,
        ui: UiSessions | None = None,
    ) -> None:
        self._clock, self._wall, self._spawn = clock, wall, spawn
        self.audit = audit or Audit(wall=wall)
        self._sources = sources or registry.sources
        self.ui = ui or UiSessions(clock=clock, wall=wall)
        self._lock = threading.Lock()
        self._sessions: set[str] = set()
        self._plans: dict[str, Plan] = {}
        self._jobs: dict[str, Job] = {}
        self._running: Job | None = None
        self.prepare_window = Window(PREPARE_LIMIT, PREPARE_WINDOW, clock)
        self.apply_window = Window(APPLY_LIMIT, APPLY_WINDOW, clock)
        self.pin_window = Window(PIN_LIMIT, PIN_WINDOW, clock)

    # ------------------------------------------------------------------ sessions and state

    def session(self, presented: str | None) -> tuple[str, bool]:
        """``(session id, minted)``: the presented one when this process gave it, else a new one."""
        with self._lock:
            if presented is not None and presented in self._sessions:
                return presented, False
            minted = secrets.token_urlsafe(32)
            self._sessions.add(minted)
            return minted, True

    def rotate(self, old: str) -> str:
        """A new session id in place of ``old``, whose plans become void (a pairing). The lock
        order is this service's, then ``self.ui``'s; ``UiSessions`` never calls back under its
        own lock."""
        with self._lock:
            self._sessions.discard(old)
            for key in [k for k, plan in self._plans.items() if plan.session == old]:
                del self._plans[key]
            fresh = secrets.token_urlsafe(32)
            self._sessions.add(fresh)
            return fresh

    def require_ui(self, session: str | None, kind: str, action: str, name: str) -> None:
        """``not_ui_session`` unless ``session`` holds a live UI-session grant."""
        if self.ui.granted(session) is None:
            raise forbid(
                "not_ui_session", TERMINAL_ONLY.format(kind=kind, action=action, name=name)
            )

    def known(self, presented: str | None) -> bool:
        with self._lock:
            return presented is not None and presented in self._sessions

    def _busy(self) -> None:
        if self._running is not None and not self._running.done.is_set():
            raise Refused("BUSY", "change_running", "a plugin change is running; wait for it")

    def take(self, window: Window, step: str) -> None:
        with self._lock:
            if not window.take():
                raise Refused(
                    "RATE_LIMITED",
                    "rate_limited",
                    f"too many {step} calls; wait a minute and try again",
                )

    def capabilities(self, *, local: bool, session: str | None) -> dict[str, Any]:
        """What this machine offers by click (``vt.plugins.changes.v1``), for the page."""
        state = self.ui.state(session if self.known(session) else None)
        return offered(local=local, ui=state)

    # ------------------------------------------------------------------ prepare

    def prepare(self, session: str, request: dict[str, Any], settings: Settings) -> dict[str, Any]:
        """Show and keep the plan of ``request``; ``changePrepareResponse``."""
        kind, action, name = request["kind"], request["action"], request["name"]
        if kind != "js":
            self.require_ui(session, kind, action, name)
        with self._lock:
            self._busy()
        if action == "update" and (renamed := lookup.renamed(name)) is not None:
            raise config_refusal(ConfigError(renamed))
        if kind != "js":
            fields = items.prepare(request, settings, list(self._sources()))
            plan = self._plan(session, fields.pop("plugin_id"), request, **fields)
            if action == "remove" and plan.kind in PYTHON_KINDS:
                plan.review.update(facts.accounts_of_removal(Path(settings.home), plan.plugin_id))
            return self._keep(plan, settings)
        have = git_version()
        if action in ("install", "update") and (have is None or have < rules.MIN_GIT):
            raise Refused("UNAVAILABLE", "no_git", "JS plugins need git 2.43 or newer")
        try:
            plugin_id = plugin_id_of(name)
        except ConfigError as exc:
            raise Refused("INVALID", "bad_request", rules._clean(str(exc), 300)) from None
        if action in ("install", "update"):
            plan = self._prepare_install(session, plugin_id, request, settings)
        else:
            plan = self._prepare_local(session, plugin_id, request)
        return self._keep(plan, settings)

    def _keep(self, plan: Plan, settings: Settings) -> dict[str, Any]:
        if plan.action == "remove":
            plan.review["stops"] = removal.stops_of_removal(settings, plan.kind, plan.plugin_id)
        with self._lock:
            self._purge()
            self._plans[plan.confirm_id] = plan
        return {
            "confirm_id": plan.confirm_id,
            "expires_at": stamp(self._wall() + CONFIRM_SECONDS),
            "review": plan.review,
        }

    def _plan(self, session: str, plugin_id: str, request: dict[str, Any], **kw: Any) -> Plan:
        kind = kw.get("kind", "js")
        review = {
            "kind": kind,
            "name": plugin_id,
            "from_version": kw["from_version"],
            "to_version": kw["to_version"],
            "commit": kw["commit"],
            "source_url": kw["source_url"],
            "manifest": kw["manifest"],
            "widened": widened(kw["old"], kw["manifest"]),
            # a profile of either kind names no host, so there is nothing to compare
            "compared": kw["from_version"] is None
            or kw["manifest"] is None
            or kw["old"] is not None
            or kind in ("profile", "execution-profile"),
            "yanked": kw.get("yanked", False),
            "runs_code": kind in PYTHON_KINDS,
            "files": kw.get("files", 0),
            "size_bytes": kw.get("size", 0),
            **facts.review_facts(kind, plugin_id, kw["manifest"]),
        }
        return Plan(
            confirm_id=secrets.token_urlsafe(24),
            session=session,
            action=request["action"],
            plugin_id=plugin_id,
            from_version=kw["from_version"],
            to_version=kw["to_version"],
            commit=kw["commit"],
            content_id=kw.get("content_id"),
            source_url=kw["source_url"],
            allow_yanked=request["allow_yanked"],
            expires=self._clock() + CONFIRM_SECONDS,
            review=review,
            kind=kind,
            line=kw.get("line"),
        )

    def _prepare_local(self, session: str, plugin_id: str, request: dict[str, Any]) -> Plan:
        """``use`` (a rollback to an installed version) and ``remove``: nothing is read from a
        source."""
        found = installed(plugin_id)
        if found is None:
            raise Refused("NOT_FOUND", "unknown_plugin", f"{plugin_id} is not installed")
        old = manifest_at(plugin_id, str(found.current))
        record_url = ((found.record or {}).get("source") or {}).get("url")
        record_url = None if record_url is None else rules._clean(str(record_url), 300)
        if request["action"] == "remove":
            return self._plan(
                session,
                plugin_id,
                request,
                from_version=found.current,
                to_version=None,
                commit=found.commit,
                source_url=record_url,
                manifest=None,
                old=old,
            )
        version = request["version"]
        have = {row["version"]: row for row in found.versions}
        if version not in have:
            raise Refused(
                "NOT_FOUND",
                "unknown_version",
                f"{plugin_id} {rules._clean(version, 64)} is not installed",
            )
        manifest = manifest_at(plugin_id, version)
        if manifest is None:
            raise Refused("INVALID", "check_failed", f"{plugin_id} {version} cannot be used")
        return self._plan(
            session,
            plugin_id,
            request,
            from_version=found.current,
            to_version=version,
            commit=have[version]["commit"],
            source_url=record_url,
            manifest=manifest,
            old=old,
        )

    def _choose(self, plugin_id: str, request: dict[str, Any]) -> tuple[Any, CatalogVersion]:
        """The catalog item and the version ``request`` names, with the yank rule."""
        try:
            item = plugin_install.find_item(plugin_id, list(self._sources()))
        except CatalogUnavailable as exc:
            raise Refused(
                "UNAVAILABLE", "catalog_unavailable", rules._clean(str(exc), 300)
            ) from None
        except ConfigError as exc:
            raise Refused("NOT_FOUND", "unknown_plugin", rules._clean(str(exc), 300)) from None
        if item.entry.kind != "js":
            raise Refused("INVALID", "bad_request", f"{plugin_id} is a {item.entry.kind} item")
        wanted = None if request["version"] == "latest" else request["version"]
        try:
            chosen = item.entry.resolve(wanted)
        except ConfigError as exc:
            raise Refused("NOT_FOUND", "unknown_version", rules._clean(str(exc), 300)) from None
        if chosen.yanked and not request["allow_yanked"]:
            raise forbid(
                "yanked_not_allowed",
                f"{plugin_id} {chosen.version} is yanked; choose it on purpose",
            )
        return item, chosen

    def _prepare_install(
        self, session: str, plugin_id: str, request: dict[str, Any], settings: Settings
    ) -> Plan:
        found = installed(plugin_id)
        if request["action"] == "update":
            if found is None:
                raise Refused("NOT_FOUND", "unknown_plugin", f"{plugin_id} is not installed")
            if found.pinned and request["version"] == "latest":
                raise Refused(
                    "INVALID", "pinned", f"{plugin_id} is pinned at {found.current}: name a version"
                )
        item, chosen = self._choose(plugin_id, request)
        recorded = _Recorded(item.source)
        try:
            doc = plugin_install.install(
                plugin_id,
                chosen.version,
                settings=settings,
                allow_yanked=request["allow_yanked"],
                dry_run=True,
                notice=lambda _t: None,
                progress=lambda *_a, **_k: None,
                sources=[recorded],
            )
        except CatalogUnavailable as exc:
            raise Refused(
                "UNAVAILABLE", "catalog_unavailable", rules._clean(str(exc), 300)
            ) from None
        except ConfigError as exc:
            raise config_refusal(exc) from None
        if recorded.staged is None:
            raise Refused("INVALID", "check_failed", f"{plugin_id} {chosen.version} was not read")
        old = None if found is None else manifest_at(plugin_id, str(found.current))
        return self._plan(
            session,
            plugin_id,
            request,
            from_version=None if found is None else found.current,
            to_version=chosen.version,
            commit=recorded.staged.revision,
            content_id=recorded.staged.content_id,
            source_url=item.source.url,
            manifest=doc.get("manifest"),
            old=old,
            yanked=chosen.yanked,
            files=recorded.files,
            size=recorded.size,
            line=None if chosen.commit is None else items.fingerprint(item, chosen.version),
        )

    def _purge(self) -> None:
        now = self._clock()
        for key in [k for k, plan in self._plans.items() if plan.expires + 600 < now]:
            del self._plans[key]

    # ------------------------------------------------------------------ apply and the job

    def apply(self, session: str | None, confirm: str, settings: Settings, origin: str) -> Job:
        """Start the job of the plan ``confirm`` names; the plan is used once, by its session."""
        with self._lock:
            plan = self._plans.get(confirm)
            if plan is None:
                raise forbid("confirm_unknown", "this confirmation is not one this server gave")
            if plan.session != session:
                del self._plans[confirm]
                raise self._about(
                    plan,
                    forbid(
                        "confirm_other_session", "this confirmation was given to another session"
                    ),
                )
            if plan.used:
                raise self._about(plan, forbid("confirm_used", "this confirmation was used"))
            if self._clock() > plan.expires:
                raise self._about(plan, forbid("confirm_expired", "this confirmation expired"))
            if plan.kind != "js":  # the grant may have ended since the review
                try:
                    self.require_ui(session, plan.kind, plan.action, plan.plugin_id)
                except Refused as exc:
                    raise self._about(plan, exc) from None
            self._busy()
            plan.used = True
        try:
            self._recheck(plan)
        except Refused as exc:
            raise self._about(plan, exc) from None
        job = Job(job_id="job-" + secrets.token_hex(8), session=plan.session, plan=plan)
        with self._lock:
            self._busy()
            self._running = job
            self._jobs[job.job_id] = job
            for old in list(self._jobs)[:-_KEEP_JOBS]:
                if self._jobs[old].done.is_set():
                    del self._jobs[old]
        self._spawn(lambda: self._run(job, settings, origin))
        return job

    @staticmethod
    def _about(plan: Plan, exc: Refused) -> Refused:
        exc.context = {
            "action": plan.action,
            "kind": plan.kind,
            "name": plan.plugin_id,
            "from": plan.from_version,
            "to": plan.to_version,
            "commit": plan.commit,
            "source_url": plan.source_url,
        }
        return exc

    def _recheck(self, plan: Plan) -> None:
        """The plan still holds: the catalog line is the reviewed one (a version without a commit:
        the repository is at the reviewed one) and the version is still allowed (an install or
        update), or the plugin is still at the reviewed version."""
        if plan.kind != "js":
            items.recheck(plan, list(self._sources()))
            return
        if plan.action not in ("install", "update"):
            found = installed(plan.plugin_id)
            if (None if found is None else found.current) != plan.from_version:
                raise forbid("state_moved", f"{plan.plugin_id} changed after the review")
            return
        from vector_trading.services import plugin_packages

        for source in self._sources():  # the newest catalog, at most one read a minute
            with contextlib.suppress(CatalogUnavailable):
                source.catalog(refresh=True)
        request = {"version": plan.to_version, "allow_yanked": plan.allow_yanked}
        item, chosen = self._choose(plan.plugin_id, request)
        if plan.line is not None or chosen.commit is not None:
            if items.fingerprint(item, chosen.version) != plan.line:
                raise items.line_moved(plan)
            return
        try:
            head = rules._resolve_head(plugin_packages.git_url(item.source))
        except (ConfigError, DataError) as exc:
            raise Refused(
                "UNAVAILABLE", "source_unavailable", rules._clean(str(exc), 300)
            ) from None
        if head != plan.commit:
            raise forbid(
                "commit_moved",
                f"the repository moved from {plan.commit} to {head} after the review; "
                "nothing was changed: review it again",
            )

    def _work(self, job: Job, settings: Settings) -> dict[str, Any]:
        plan = job.plan
        progress, note = job.step, job.note
        if plan.kind != "js":
            doc = items.work(
                plan, settings, list(self._sources()), progress, notice=note, cancel=job.token
            )
            return {"display_name": plugin_install.catalog_name(plan.plugin_id), **doc}
        from vector_trading.services import plugin_js_versions as versions

        if plan.action == "use":
            return versions.js_use(
                plan.plugin_id, str(plan.to_version), notice=note, progress=progress
            )
        if plan.action == "remove":
            return versions.js_remove(plan.plugin_id, notice=note, progress=progress)
        sources = [
            _Recorded(source, pin=(str(plan.commit), str(plan.content_id)))
            for source in self._sources()
        ]
        return plugin_install.install(
            plan.plugin_id,
            plan.to_version,
            settings=settings,
            allow_yanked=plan.allow_yanked,
            dry_run=False,
            notice=note,
            progress=progress,
            sources=sources,
        )

    def _run(self, job: Job, settings: Settings, origin: str) -> None:
        plan = job.plan
        result = "failed"
        reason = "job_failed"
        try:
            with plugin_lines.lines_to(job.note):
                job.result = self._work(job, settings)
            job.end("succeeded")
            result = "changed" if job.result.get("status") == "changed" else "unchanged"
        except CancelledError:
            job.end("cancelled", "the change was cancelled; nothing was installed")
            reason = "cancelled"
        except (ConfigError, DataError, OSError) as exc:
            job.end("failed", rules._clean(str(exc), 2000))
        except Exception as exc:  # a job always ends with a state
            job.end("failed", rules._clean(f"{type(exc).__name__}: {exc}", 2000))
        finally:
            job.done.set()
            self.audit.write(
                step="apply",
                action=plan.action,
                kind=plan.kind,
                name=plan.plugin_id,
                **{"from": plan.from_version},
                to=plan.to_version,
                commit=plan.commit,
                source_url=plan.source_url,
                origin=origin,
                session=plan.session,
                result=result,
                reason=None if result != "failed" else reason,
            )

    def job(self, session: str | None, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None or job.session != session:
            raise Refused("NOT_FOUND", "unknown_job", "no such change job for this session")
        return job

    def cancel(self, session: str | None, job_id: str) -> Job:
        """Ask the job of this session to stop at its next stage (CCR-41-13)."""
        job = self.job(session, job_id)
        refusal = job.request_cancel()
        if refusal is not None:
            raise refusal
        return job

    # ------------------------------------------------------------------ pin

    def pin(
        self, request: dict[str, Any], session: str | None, settings: Settings
    ) -> dict[str, Any]:
        """``changePinResponse``: pin an installed plugin at ``version`` (a JS plugin switches to
        it), or take the pin off (``version`` null). No confirmation: it runs no code. Any kind
        but ``js`` needs a paired session."""
        kind, name, version = request["kind"], request["name"], request["version"]
        if kind != "js":
            self.require_ui(session, kind, "pin", name)
        with self._lock:
            self._busy()
        if kind != "js":
            return items.pin(request, settings)
        try:
            plugin_id = plugin_id_of(name)
        except ConfigError as exc:
            raise Refused("INVALID", "bad_request", rules._clean(str(exc), 300)) from None
        if installed(plugin_id) is None:
            raise Refused("NOT_FOUND", "unknown_plugin", f"{plugin_id} is not installed")
        from vector_trading.services import plugin_js_versions as versions

        def quiet(*_a: Any, **_k: Any) -> None:
            return None

        try:
            if version is None:
                versions.js_unpin(plugin_id, notice=quiet, progress=quiet)
            else:
                versions.js_pin(plugin_id, version, notice=quiet, progress=quiet)
        except ConfigError as exc:
            raise config_refusal(exc) from None
        found = installed(plugin_id)
        return {
            "kind": "js",
            "name": plugin_id,
            "pinned": bool(found and found.pinned),
            "version": None if found is None else found.current,
        }
