import hashlib
import json
from datetime import date, time, timedelta
from functools import wraps
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import Allocation, Block, BlockTemplate, DayHours, DayPlan, LoginAttempt, Note, PeriodGoal, PlanningRule, PushSubscription, Session, Task
from . import push, planning, reviews
from .recurrence import freeze_elapsed, materialize, rebuild_future, validate_template
from .services import (
    Conflict,
    daily_tasks,
    activate_work_task,
    get_day_hours,
    workday_bounds,
    block_bounds,
    calendar_day,
    check_room,
    complete,
    instant,
    local_day,
    next_focus,
    plan,
    preferences,
    record_meeting,
    record_focus,
    resize_session,
    serialize_block,
    serialize_session,
    settle,
    start_session,
    track_top_task,
    close_task_span,
    choose_topic,
    focus_topic_key,
    session_topic,
    live_focus_tasks,
    work_at,
    fit_focus_before,
    pending_break,
    start_break,
    can_auto_start,
    summary,
)


def api(methods):
    def decorate(fn):
        @wraps(fn)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return JsonResponse(
                    {"error": "Your session has expired. Please sign in again."}, status=401
                )
            if request.method not in methods:
                return JsonResponse({"error": "Method not allowed."}, status=405)
            try:
                data = json.loads(request.body or b"{}") if request.method != "GET" else {}
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object.")
                with transaction.atomic():
                    prefs = preferences(request.user)
                    now = timezone.now()
                    today = calendar_day(prefs, now)
                    freeze_elapsed(request.user, prefs, today)
                    materialize(request.user, today, today + timedelta(days=1), today)
                    active = settle(request.user, prefs, now)
                    activate_work_task(request.user, prefs, now, active)
                    track_top_task(active, now)
                    planning.ensure_reservations(request.user, prefs, now)
                    reviews.ensure_daily(request.user, prefs, now)
                    return fn(request, data, prefs, now, active, *args, **kwargs)
            except Conflict as error:
                return JsonResponse({"error": str(error)}, status=409)
            except (ValueError, TypeError, KeyError, ZoneInfoNotFoundError) as error:
                return JsonResponse({"error": str(error) or "Invalid input."}, status=400)
            except (
                Task.DoesNotExist,
                Session.DoesNotExist,
                Block.DoesNotExist,
                BlockTemplate.DoesNotExist,
                PeriodGoal.DoesNotExist,
                PlanningRule.DoesNotExist,
            ):
                return JsonResponse({"error": "Item not found."}, status=404)
            except IntegrityError:
                return JsonResponse(
                    {"error": "This changed in another tab. Refresh and try again."}, status=409
                )

        return wrapped

    return decorate


def text(data, key, limit, default=""):
    value = data.get(key, default)
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{key} must be text, at most {limit} characters.")
    return value.strip()


def integer(data, key, minimum, maximum):
    value = data.get(key)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{key} must be a whole number from {minimum} to {maximum}.")
    return value


def parse_day(value):
    day = date.fromisoformat(value)
    if not date(1970, 1, 1) <= day <= date(2100, 12, 31):
        raise ValueError("Choose a date between 1970 and 2100.")
    return day


def clock(value):
    parsed = time.fromisoformat(value)
    if parsed.tzinfo or parsed.second or parsed.microsecond:
        raise ValueError("Use a local time in HH:MM format.")
    return parsed


def period_date(period, day):
    return planning.period_date(period, day)


class ThrottledLoginView(LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        now = timezone.now()
        # REMOTE_ADDR is deliberately not taken from an untrusted forwarded header.
        keys = [
            ("ip:" + request.META.get("REMOTE_ADDR", ""), 30),
            ("user:" + request.POST.get("username", "").strip().casefold()[:150], 10),
        ]
        denied = False
        with transaction.atomic():
            LoginAttempt.objects.filter(window_start__lt=now - timedelta(days=1)).delete()
            for raw, limit in keys:
                key = hashlib.sha256(raw.encode()).hexdigest()
                attempt, _ = LoginAttempt.objects.get_or_create(
                    key=key, defaults={"window_start": now}
                )
                if attempt.window_start < now - timedelta(minutes=15):
                    attempt.window_start, attempt.count = now, 0
                attempt.count += 1
                attempt.save()
                denied |= attempt.count > limit
        if denied:
            response = render(
                request,
                self.template_name,
                {"form": self.get_form(), "throttled": True},
                status=429,
            )
            response["Retry-After"] = "900"
            return response
        return super().post(request, *args, **kwargs)


@login_required
@require_GET
def home(request):
    return render(request, "focus/app.html")


@require_GET
def health(request):
    return HttpResponse("ok", content_type="text/plain")


@require_GET
def service_worker(request):
    response = HttpResponse(
        (Path(settings.BASE_DIR) / "static" / "sw.js").read_text(),
        content_type="application/javascript",
    )
    response["Cache-Control"] = "no-cache"
    return response


def day_data(user, prefs, day, now, sessions=None, blocks=None, completed_tasks=None, goals=None, hours=None, daily_goal=None):
    sessions = (
        list(
            Session.objects.filter(user=user, date=day)
            .exclude(status="cancelled")
            .select_related("block__goal_plan").prefetch_related("allocations")
        )
        if sessions is None
        else sessions
    )
    if blocks is None:
        reviews.ensure_daily(user, prefs, now, day)
        materialize(user, day, day + timedelta(days=int(prefs.day_rollover != time(0))), calendar_day(prefs, now))
        blocks = list(Block.objects.filter(user=user, date__range=(day, day + timedelta(days=1)),
                                           deleted=False).select_related("goal_plan").prefetch_related("session_set"))
    blocks = [b for b in blocks if local_day(prefs, block_bounds(b, prefs)[0]) == day
              and not any(s.status != "cancelled" and s.date != day for s in b.session_set.all())]
    if completed_tasks is None:
        completed_tasks = list(Task.objects.filter(user=user, done=True, completed_on=day)
                               .values("id", "title", "completed_on"))
    if goals is None:
        goals = list(Task.objects.filter(user=user, goal_date=day, archived=False)
                     .values("id", "title", "done"))
    if daily_goal is None:
        daily_goal = DayPlan.objects.filter(user=user, date=day).values_list("goal", flat=True).first() or ""
    hours = hours if hours is not None else get_day_hours(prefs, day)
    work_start, work_end = workday_bounds(day, prefs, hours)
    return {
        "date": day.isoformat(),
        "daily_goal": daily_goal,
        "workday": {"start_time": str(hours.start)[:5], "end_time": str(hours.end)[:5],
                    "start": work_start.isoformat(), "end": work_end.isoformat(),
                    "customized": hours.pk is not None},
        "completed_tasks": completed_tasks,
        "goals": goals,
        "sessions": [serialize_session(s, now) for s in sessions],
        "blocks": [serialize_block(b, prefs) for b in blocks],
        "plan": plan(day, prefs, blocks, sessions, now, hours=hours),
        "summary": summary(sessions),
    }


@api(["GET"])
def state(request, data, prefs, now, active):
    day = parse_day(request.GET.get("date", local_day(prefs, now).isoformat()))
    rest = (
        Session.objects.filter(user=request.user, status="completed", break_until__gt=now)
        .order_by("-ended_at")
        .first()
    )
    pending = (
        Session.objects.filter(user=request.user, status="completed", reviewed=False)
        .select_related("block__goal_plan").prefetch_related("allocations")
        .order_by("-ended_at")[:10]
    )
    today = local_day(prefs, now)
    tasks = list(daily_tasks(request.user, prefs, now).values(
        "id", "title", "done", "position", "completed_on", "carried_from_id"
    ))
    # Keep legacy, undated completions accessible until explicitly dated.
    tasks += list(Task.objects.filter(user=request.user, archived=False, done=True,
                                     goal_date__isnull=True, completed_on__isnull=True)
                  .values("id", "title", "done", "position", "completed_on", "carried_from_id"))
    past_tasks = Task.objects.filter(user=request.user, goal_date__lt=today, archived=False)
    source_dates = list(past_tasks.order_by("goal_date").values_list("goal_date", flat=True).distinct())
    previous_day = reviews.previous_active_day(request.user, today) or (source_dates[-1] if source_dates else today - timedelta(days=1))
    if request.GET.get("task_day"):
        previous_day = parse_day(request.GET["task_day"])
        if previous_day >= today:
            raise ValueError("Choose a previous day for task history.")
    all_open = request.GET.get("task_mode") == "all"
    if all_open:
        # A carried task's latest copy owns its open state, including after cleanup.
        superseded = Task.objects.filter(user=request.user, carried_from__isnull=False).values("carried_from_id")
        source_tasks = Task.objects.filter(user=request.user, archived=False, done=False).filter(
            Q(goal_date__lte=today) | Q(goal_date__isnull=True)).exclude(pk__in=superseded).order_by("-goal_date", "position", "id")
    else:
        source_tasks = past_tasks.filter(goal_date=previous_day).order_by("done", "position", "id")
    today_plan = DayPlan.objects.filter(user=request.user, date=today).first()
    day_plan = {"date": today.isoformat(),
                "goal": today_plan.goal if today_plan else "",
                "ready": today_plan is not None,
                "previous_date": previous_day.isoformat(),
                "source_mode": "all" if all_open else "day",
                "older_date": next((day.isoformat() for day in reversed(source_dates) if day < previous_day), None),
                "newer_date": next((day.isoformat() for day in source_dates if day > previous_day), None),
                "previous_tasks": list(source_tasks.values("id", "title", "done", "goal_date"))}
    live_block = None
    for block in Block.objects.filter(user=request.user, date=calendar_day(prefs, now), deleted=False).exclude(kind="work"):
        start, end = block_bounds(block, prefs)
        if start <= now < end:
            live_block = serialize_block(block, prefs)
            live_block["tracked"] = block.session_set.exclude(status="cancelled").exists()
            break
    next_seconds, next_block = next_focus(request.user, prefs, now)
    latest = (
        Session.objects.filter(user=request.user, date=local_day(prefs, now), status="completed")
        .select_related("block__goal_plan").prefetch_related("allocations")
        .order_by("-ended_at")
        .first()
    )
    first_task = daily_tasks(request.user, prefs, now).filter(done=False).first()
    waiting_break = pending_break(request.user, prefs, now)
    return JsonResponse(
        {
            "now": now.isoformat(),
            "default_topic": first_task.title if first_task else "Open focus",
            "can_auto_start": can_auto_start(request.user, prefs, now, active),
            "pending_break": serialize_session(waiting_break, now) if waiting_break else None,
            "today": local_day(prefs, now).isoformat(),
            "preferences": {
                "auto_focus": prefs.auto_focus,
                "auto_break": prefs.auto_break,
                "timezone": prefs.timezone,
                "day_rollover": str(prefs.day_rollover)[:5],
                "day_start": str(prefs.day_start)[:5],
                "day_end": str(prefs.day_end)[:5],
                "focus_minutes": prefs.focus_minutes,
                "short_break": prefs.short_break,
                "long_break": prefs.long_break,
                "long_every": prefs.long_every,
            },
            "tasks": tasks,
            "day_plan": day_plan,
            "planning": planning.snapshot(request.user, prefs, now),
            "live_block": live_block,
            "next_seconds": next_seconds,
            "next_requested": prefs.next_focus_seconds or prefs.focus_minutes * 60,
            "next_block": serialize_block(next_block, prefs) if next_block else None,
            "last_completed": serialize_session(latest, now) if latest else None,
            "active": serialize_session(active, now) if active else None,
            "break_until": rest.break_until.isoformat() if rest else None,
            "pending": [serialize_session(s, now) for s in pending],
            "day": day_data(request.user, prefs, day, now),
        }
    )


@api(["GET"])
def history(request, data, prefs, now, active):
    start = parse_day(request.GET.get("start", local_day(prefs, now).isoformat()))
    end = parse_day(request.GET["end"]) if "end" in request.GET else start + timedelta(days=6)
    if not 0 <= (end - start).days <= 111:
        raise ValueError("Load at most 112 days at a time.")
    materialize(request.user, start, end + timedelta(days=int(prefs.day_rollover != time(0))), calendar_day(prefs, now))
    planning.ensure_reservations(request.user, prefs, now, start, end)
    sessions = list(
        Session.objects.filter(user=request.user, date__range=(start, end))
        .exclude(status="cancelled")
        .select_related("block__goal_plan").prefetch_related("allocations")
    )
    blocks = list(Block.objects.filter(user=request.user,
        date__range=(start, end + timedelta(days=1)), deleted=False).select_related("goal_plan").prefetch_related("session_set"))
    sessions_by_day = {}
    for session in sessions:
        sessions_by_day.setdefault(session.date, []).append(session)
    daily_goals = dict(DayPlan.objects.filter(user=request.user, date__range=(start, end)).values_list('date', 'goal'))
    blocks_by_day = {}
    for block in blocks:
        day = local_day(prefs, block_bounds(block, prefs)[0])
        blocks_by_day.setdefault(day, []).append(block)
    completed_by_day = {}
    for task in (Task.objects.filter(user=request.user, done=True, completed_on__range=(start, end))
                 .values("id", "title", "completed_on")):
        completed_by_day.setdefault(task["completed_on"], []).append(task)
    goals_by_day = {}
    for goal in Task.objects.filter(user=request.user, goal_date__range=(start, end), archived=False).values(
            "id", "title", "done", "goal_date"):
        goals_by_day.setdefault(goal["goal_date"], []).append(goal)
    default_hours = SimpleNamespace(start=prefs.day_start, end=prefs.day_end, pk=None)
    hours_by_day = {h.date: h for h in DayHours.objects.filter(user=request.user, date__range=(start, end))}
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    note_rows = list(
        Note.objects.filter(user=request.user).filter(
            Q(date__range=(min(start.replace(day=1), period_date("week", start)), end)) | Q(period="quarter", date__range=(period_date("quarter", start), end)))
    )
    period_summaries = {}
    for session in sessions:
        for period in ["week", "month"]:
            key = f"{period}:{period_date(period, session.date)}"
            period_summaries.setdefault(key, []).append(session)
    return JsonResponse(
        {
            "days": [
                day_data(
                    request.user,
                    prefs,
                    day,
                    now,
                    sessions_by_day.get(day, []),
                    blocks_by_day.get(day, []),
                    completed_by_day.get(day, []),
                    goals_by_day.get(day, []),
                    hours_by_day.get(day, default_hours),
                    daily_goals.get(day, ""),
                )
                for day in days
            ],
            "summary": summary(sessions),
            "notes": {f"{n.period}:{n.date}": n.text for n in note_rows},
            "period_goals": {f"{g.period}:{g.date}": g.text for g in PeriodGoal.objects.filter(period__in=planning.PERIODS,
                user=request.user, date__range=(min(period_date("quarter", start), period_date("week", start)), end))},
            "period_summaries": {key: summary(rows) for key, rows in period_summaries.items()},
            "previous": (start - timedelta(days=7)).isoformat(),
            "next": (end + timedelta(days=1)).isoformat(),
        }
    )


@api(["GET", "POST"])
def companion_push(request, data, prefs, now, active):
    key = push.identity(request.build_absolute_uri("/").replace("http://", "https://", 1))
    subscription = push.current_subscription(request)
    if request.method == "GET":
        return JsonResponse({"public_key": key.public_key, "enabled": subscription is not None,
            "devices": PushSubscription.objects.filter(user=request.user).count(),
            "worker_online": bool(key.worker_seen_at and now - key.worker_seen_at < timedelta(seconds=45))})
    action = data.get("action")
    if action == "subscribe":
        endpoint, keys = push.subscription_keys(data.get("subscription"))
        existing = PushSubscription.objects.filter(endpoint=endpoint).first()
        if existing and existing.user_id != request.user.id:
            raise Conflict("This browser is connected to another account. Sign out of that account first.")
        if not existing and PushSubscription.objects.filter(user=request.user).count() >= 10:
            raise ValueError("At most 10 companion devices can be connected to an account.")
        label = text(data, "label", 80, "Companion device") or "Companion device"
        connected, _ = PushSubscription.objects.update_or_create(endpoint=endpoint,
            defaults={"user": request.user, "label": label, **keys},
            create_defaults={"user": request.user, "label": label, "created_at": now, **keys})
        if subscription and subscription.id != connected.id:
            subscription.delete()
        response = JsonResponse({"ok": True})
        response.set_signed_cookie(push.COOKIE, str(connected.id), salt="companion", max_age=60*60*24*365,
                                   secure=not settings.DEBUG, httponly=True, samesite="Lax")
        return response
    if action == "unsubscribe":
        if subscription:
            subscription.delete()
        response = JsonResponse({"ok": True})
        response.delete_cookie(push.COOKIE, samesite="Lax")
        return response
    if action == "test":
        if subscription is None:
            raise ValueError("Connect this device before sending a test.")
        if subscription.last_test_at and now - subscription.last_test_at < timedelta(seconds=15):
            raise ValueError("Wait a few seconds before sending another test.")
        push.queue_test(subscription, now)
        subscription.last_test_at = now
        subscription.save(update_fields=["last_test_at"])
        return JsonResponse({"ok": True})
    raise ValueError("Unknown companion notification action.")


@api(["POST"])
def day_hours_save(request, data, prefs, now, active):
    day = parse_day(data["date"])
    if data.get("reset") is True:
        DayHours.objects.filter(user=request.user, date=day).delete()
    else:
        start, end = clock(data["start"]), clock(data["end"])
        if start >= end:
            raise ValueError("Day end must be after its start.")
        workday_bounds(day, prefs, SimpleNamespace(start=start, end=end))
        DayHours.objects.update_or_create(user=request.user, date=day, defaults={"start": start, "end": end})
    reviews.ensure_daily(request.user, prefs, now, day)
    return JsonResponse({"ok": True})


def check_goal_day(data, prefs, now):
    day = local_day(prefs, now)
    if "date" in data and parse_day(data["date"]) != day:
        raise Conflict("A new day has begun. Refresh to plan today.")
    return day


@api(["POST"])
def day_plan_save(request, data, prefs, now, active):
    day = check_goal_day(data, prefs, now)
    # An explicit date prevents a stale planning dialog from starting another day.
    if "date" not in data:
        raise ValueError("Choose the day you are planning.")
    plan, _ = DayPlan.objects.get_or_create(user=request.user, date=day)
    if "goal" in data:
        plan.goal = " ".join(text(data, "goal", 200).split())
        plan.save(update_fields=["goal"])
    return JsonResponse({"ok": True})


@api(["POST"])
def task_carry(request, data, prefs, now, active):
    day = check_goal_day(data, prefs, now)
    source = Task.objects.filter(Q(goal_date__lt=day) | Q(goal_date__isnull=True)).get(
        user=request.user, id=integer(data, "task_id", 1, 2**53 - 1), archived=False)
    existing = Task.objects.filter(user=request.user, goal_date=day, carried_from=source).first()
    if existing and not existing.archived:
        return JsonResponse({"id": existing.id})
    if daily_tasks(request.user, prefs, now).filter(done=False).count() >= 200:
        raise ValueError("Complete or remove goals before adding more (200 pending goals maximum).")
    last = daily_tasks(request.user, prefs, now).aggregate(last=Max("position"))["last"] or 0
    if existing:
        existing.archived, existing.position = False, last + 1
        existing.save(update_fields=["archived", "position"])
        task = existing
    else:
        task = Task.objects.create(user=request.user, goal_date=day, carried_from=source,
                                   title=source.title, position=last + 1)
    track_top_task(active, now)
    return JsonResponse({"id": task.id}, status=201)


@api(["POST"])
def task_create(request, data, prefs, now, active):
    title = text(data, "title", 200)
    if not title:
        raise ValueError("Give your task a name.")
    check_goal_day(data, prefs, now)
    if daily_tasks(request.user, prefs, now).filter(done=False).count() >= 200:
        raise ValueError("Complete or archive tasks before adding more (200 pending tasks maximum).")
    last = daily_tasks(request.user, prefs, now).aggregate(last=Max("position"))["last"] or 0
    task = Task.objects.create(user=request.user, title=title, position=last + 1, goal_date=local_day(prefs, now))
    track_top_task(active, now)
    return JsonResponse({"id": task.id}, status=201)


@api(["POST"])
def task_reorder(request, data, prefs, now, active):
    ids = data.get("ids")
    if not isinstance(ids, list) or any(type(pk) is not int for pk in ids):
        raise ValueError("Choose a valid task order.")
    tasks = list(daily_tasks(request.user, prefs, now).filter(done=False))
    if len(ids) != len(tasks) or set(ids) != {task.id for task in tasks}:
        raise Conflict("The task list changed. Refresh and try again.")
    positions = {pk: position for position, pk in enumerate(ids)}
    for task in tasks:
        task.position = positions[task.id]
    Task.objects.bulk_update(tasks, ["position"])
    track_top_task(active, now)
    return JsonResponse({"ok": True})


@api(["POST"])
def task_update(request, data, prefs, now, active, pk):
    task = Task.objects.get(id=pk, user=request.user)
    action = data.get("action")
    legacy = task.goal_date is None and task.done and task.completed_on is None
    if legacy and action == "toggle":
        task.goal_date = local_day(prefs, now)
    if action in ["rename", "toggle", "first"] and not legacy and task.goal_date != local_day(prefs, now):
        raise Conflict("Bring this goal into today before changing it.")
    if action == "rename":
        task.title = text(data, "title", 200)
        if not task.title:
            raise ValueError("Give your task a name.")
    elif action == "toggle":
        task.done = not task.done
        task.completed_on = local_day(prefs, now) if task.done else None
    elif action == "date_completed":
        if not task.done or task.completed_on is not None:
            raise ValueError("Choose an undated completed task.")
        day = parse_day(data["date"])
        if day > local_day(prefs, now):
            raise ValueError("Completion dates cannot be in the future.")
        task.completed_on = day
        if task.goal_date is None:
            task.goal_date = day
    elif action == "archive":
        task.archived = True
    elif action == "first":
        others = daily_tasks(request.user, prefs, now).exclude(id=pk)
        from django.db.models import F

        others.update(position=F("position") + 1)
        task.position = 0
    else:
        raise ValueError("Unknown task action.")
    task.save()
    track_top_task(active, now)
    return JsonResponse({"ok": True})


@api(["POST"])
def timer(request, data, prefs, now, active):
    action = data.get("action")
    if action == "configure_auto":
        for field in ["auto_focus", "auto_break"]:
            if field in data:
                if type(data[field]) is not bool:
                    raise ValueError("Choose on or off for automatic timers.")
                setattr(prefs, field, data[field])
        latest = Session.objects.filter(user=request.user).order_by("-started_at", "-id").first()
        prefs.auto_armed = bool(prefs.auto_focus and (active or (latest and
            latest.status == "completed" and latest.date == local_day(prefs, now))))
        prefs.save(update_fields=["auto_focus", "auto_break", "auto_armed"])
        return JsonResponse({"ok": True})
    if action == "auto_start":
        if active:
            return JsonResponse({"ok": True})
        if not can_auto_start(request.user, prefs, now):
            raise Conflict("Automatic focus is waiting for available work time.")
        session = start_session(request.user, prefs, now, auto=True)
        return JsonResponse({"id": session.id}, status=201)
    if action in ["start_break", "auto_break"]:
        if action == "auto_break" and not prefs.auto_break:
            raise Conflict("Automatic breaks are switched off.")
        start_break(request.user, prefs, now)
        return JsonResponse({"ok": True})
    if action == "remove_topic":
        if not active or active.kind != "focus" or (active.block_id and active.block.kind == "planning"):
            raise Conflict("Start a focus timer before removing a task.")
        key = data.get("key")
        row = next((row for row in live_focus_tasks(active, now) if row["key"] == key), None)
        if not row:
            raise Conflict("This task is no longer in the active pomo.")
        active.excluded_topics = [*active.excluded_topics, key]
        for allocation in active.allocations.all():
            if focus_topic_key(allocation.task_id, allocation.label) == key:
                allocation.delete()
        active.title = " + ".join(a.label for a in active.allocations.all())[:200] or "Open focus"
        active.save(update_fields=["excluded_topics", "title"])
        return JsonResponse({"ok": True})
    if action == "set_topic":
        if not active or active.kind != "focus" or (active.block_id and active.block.kind == "planning"):
            raise Conflict("Start a focus timer before changing its topic.")
        close_task_span(active, now)
        choose_topic(active, prefs, now, data.get("topic"))
        task, label = session_topic(active)
        key = focus_topic_key(task.id if task else None, label)
        active.excluded_topics = [value for value in active.excluded_topics if value != key]
        active.save(update_fields=["title", "topic_mode", "work_topic", "selected_task", "excluded_topics"])
        track_top_task(active, now)
        return JsonResponse({"ok": True})
    if action == "record_meeting":
        session = record_meeting(request.user, prefs, now, integer(data, "block_id", 1, 2**53 - 1))
        return JsonResponse({"session": serialize_session(session, now)})
    if action == "set_next":
        prefs.next_focus_seconds = integer(data, "seconds", 1, 7200)
        prefs.save(update_fields=["next_focus_seconds"])
        return JsonResponse({"ok": True})
    if action == "start":
        block_id = data.get("block_id")
        if block_id is not None:
            block_id = integer(data, "block_id", 1, 2**53 - 1)
        if type(data.get("ignore_break", False)) is not bool:
            raise ValueError("Invalid break option.")
        session = start_session(request.user, prefs, now, block_id, data.get("ignore_break", False),
                                topic=data.get("topic"))
        return JsonResponse({"id": session.id}, status=201)
    if action == "skip_break":
        Session.objects.filter(user=request.user, break_until__gt=now).update(break_until=now)
        Session.objects.filter(user=request.user, pending_break_seconds__gt=0).update(pending_break_seconds=0)
        return JsonResponse({"ok": True})
    if action in ["resize", "overrun"]:
        pk = integer(data, "id", 1, 2**53 - 1)
        session = Session.objects.get(user=request.user, id=pk)
        if active and active.id != pk:
            raise Conflict("A different timer is active.")
        if session.status not in ["running", "paused", "completed"]:
            raise Conflict("This timer cannot be extended.")
        if action == "overrun":
            remaining = (
                max(0, int((session.deadline - now).total_seconds()))
                if session.status == "running"
                else session.remaining_seconds
            )
            seconds = remaining + 300
        else:
            seconds = integer(data, "seconds", 1, 43200)
        resize_session(session, request.user, prefs, now, seconds, action == "overrun")
        return JsonResponse({"ok": True})
    if (
        not active
        and action == "finish"
        and Session.objects.filter(
            user=request.user, id=data.get("id"), status="completed"
        ).exists()
    ):
        return JsonResponse({"ok": True})
    if not active or data.get("id") != active.id:
        raise Conflict("The timer changed. Refresh and try again.")
    if action == "pause":
        if active.kind == "meeting" or (active.block_id and active.block.kind == "planning"):
            raise Conflict("Reserved timers run until their scheduled end. Finish early if needed.")
        if active.status != "running":
            raise Conflict("This timer is already paused.")
        elapsed = min(
            active.remaining_seconds, max(0, int((now - active.resumed_at).total_seconds()))
        )
        active.remaining_seconds -= elapsed
        active.elapsed_seconds += elapsed
        close_task_span(active, now)
        active.status = "paused"
    elif action == "resume":
        if active.status != "paused":
            raise Conflict("This timer is already running.")
        _, reserved = next_focus(request.user, prefs, now, True)
        available = active.remaining_seconds
        if reserved:
            available = min(available, max(0, int((block_bounds(reserved, prefs)[0] - now).total_seconds())
                                           - prefs.short_break * 60))
        if available < 1:
            raise Conflict("Wait until the reserved block has ended before resuming focus.")
        active.remaining_seconds = available
        active.planned_seconds = active.elapsed_seconds + active.remaining_seconds
        active.deadline = now + timedelta(seconds=active.remaining_seconds)
        check_room(request.user, prefs, now, active.deadline)
        active.resumed_at = now
        active.status = "running"
        track_top_task(active, now)
    elif action == "finish":
        complete(active, prefs, now)
    elif action == "cancel":
        close_task_span(active, now)
        active.status = "cancelled"
        active.ended_at = now
        prefs.auto_armed = False
        prefs.save(update_fields=["auto_armed"])
    else:
        raise ValueError("Unknown timer action.")
    active.save()
    return JsonResponse({"ok": True})


@api(["POST"])
def session_create(request, data, prefs, now, active):
    title = text(data, "title", 200)
    if not title:
        raise ValueError("Enter the task worked on.")
    start = instant(parse_day(data["date"]), clock(data["start"]), prefs)
    minutes = integer(data, "minutes", 1, 720)
    session = record_focus(request.user, prefs, now, start, minutes, title)
    return JsonResponse({"session": serialize_session(session, now)}, status=201)


@api(["POST"])
def cleanup_time(request, data, prefs, now, active):
    """Explicit timeline correction; never change a live timer or its ratings."""
    def cleanup_clock(value):
        parsed = time.fromisoformat(value)
        if parsed.tzinfo or parsed.microsecond:
            raise ValueError('Use a local time.')
        return parsed
    day = parse_day(data['date'])
    start, end = instant(day, cleanup_clock(data['start']), prefs), instant(day, cleanup_clock(data['end']), prefs)
    if end <= start or end - start > timedelta(hours=12):
        raise ValueError('Choose an end after the start, within 12 hours on the same day.')
    kind = data.get('type')
    session = block = None
    if kind == 'session':
        session = Session.objects.get(user=request.user, pk=integer(data, 'id', 1, 2**53-1), status='completed')
        block = session.block
        if end > now:
            raise ValueError('Recorded work must end in the past.')
    elif kind == 'block':
        block = Block.objects.get(user=request.user, pk=integer(data, 'id', 1, 2**53-1), deleted=False)
        if block.session_set.exclude(status='cancelled').exists():
            raise Conflict('Edit the recorded session instead of its reservation.')
    elif kind != 'new':
        raise ValueError('Choose a recorded session or reservation.')
    block_kind = block.kind if block else data.get('kind', 'focus')
    materialize(request.user, day, day, calendar_day(prefs, now))
    check_room(request.user, prefs, start, end, block.pk if block else None, kind=block_kind)
    if block_kind != 'work':
        for other in Session.objects.filter(user=request.user, started_at__lt=end).exclude(status='cancelled'):
            if session and other.pk == session.pk:
                continue
            other_end = other.ended_at or (now + timedelta(seconds=other.remaining_seconds) if other.status == 'paused' else other.deadline)
            if other_end > start:
                raise Conflict('This time overlaps recorded work or a running timer.')
    if kind == 'new':
        title = text(data, 'title', 200)
        if not title:
            raise ValueError('Enter a name.')
        if block_kind == 'focus':
            record_focus(request.user, prefs, now, start, (end-start).total_seconds()/60, title)
        elif block_kind in ['break', 'meeting']:
            Block.objects.create(user=request.user, date=day, timezone=prefs.timezone,
                start=cleanup_clock(data['start']), end=cleanup_clock(data['end']), title=title, kind=block_kind, fixed=True)
        else:
            raise ValueError('Choose focus, meeting, or break.')
    if block:
        block.date, block.timezone = day, prefs.timezone
        block.start, block.end = cleanup_clock(data['start']), cleanup_clock(data['end'])
        block.fixed, block.planning_auto = True, False
        block.save()
    if session:
        session.date = local_day(prefs, start)
        session.started_at = session.resumed_at = start
        session.deadline = session.ended_at = end
        session.elapsed_seconds = session.planned_seconds = int((end-start).total_seconds())
        session.remaining_seconds = 0
        session.break_until = None
        session.pending_break_seconds = 0
        session.save()
    return JsonResponse({'ok': True})


def discard_session(session, prefs, now):
    if session.status in ['running', 'paused']:
        close_task_span(session, now)
        session.ended_at = now
        prefs.auto_armed = False
        prefs.save(update_fields=['auto_armed'])
    session.status = 'cancelled'
    session.break_until = None
    session.pending_break_seconds = 0
    session.save()


def discard_block(block, prefs, now):
    for session in block.session_set.exclude(status='cancelled'):
        discard_session(session, prefs, now)
    if block.goal_plan_id:
        block.goal_plan.reservation_skipped = True
        block.goal_plan.save(update_fields=['reservation_skipped'])
    block.deleted, block.fixed = True, True
    block.save(update_fields=['deleted', 'fixed'])


@api(["POST"])
def session_delete(request, data, prefs, now, active, pk):
    session = Session.objects.get(user=request.user, pk=pk)
    if session.block_id:
        discard_block(session.block, prefs, now)
    discard_session(session, prefs, now)
    return JsonResponse({'ok': True})


@api(["POST"])
def review(request, data, prefs, now, active, pk):
    session = Session.objects.get(id=pk, user=request.user, status="completed")
    reflection = text(data, "reflection", 2000)
    focus_score = session.focus_score
    if "focus_score" in data:
        focus_score = None if data["focus_score"] is None else integer(data, "focus_score", 0, 3)
        if session.kind != "focus" and focus_score is not None:
            raise ValueError("Focus ratings are only for focus sessions.")
    splits = data.get("allocations")
    if not isinstance(splits, list) or not 1 <= len(splits) <= 200:
        raise ValueError("Add between one and 200 tasks.")
    allocations = []
    for split in splits:
        if not isinstance(split, dict):
            raise ValueError("Invalid task allocation.")
        sand = integer(split, "sand", 0, 5)
        task = (
            Task.objects.get(user=request.user, id=integer(split, "task_id", 1, 2**53 - 1))
            if split.get("task_id") is not None
            else None
        )
        label = text(split, "label", 200)
        if not label:
            label = task.title if task else "Open focus"
        allocations.append(Allocation(session=session, task=task, label=label, sand=sand))
    effort = sum(a.sand for a in allocations)
    if effort > 5:
        raise ValueError("Use up to five sand in total.")
    session.allocations.all().delete()
    Allocation.objects.bulk_create(allocations)
    session.effort, session.reflection, session.reviewed = effort, reflection, True
    session.focus_score = focus_score
    session.title = " + ".join(a.label for a in allocations)[:200]
    session.save()
    return JsonResponse({"ok": True})


@api(["POST"])
def block_save(request, data, prefs, now, active, pk=None):
    block = (
        Block.objects.get(id=pk, user=request.user, deleted=False)
        if pk
        else Block(user=request.user)
    )
    if data.get('action') == 'delete':
        if not pk:
            raise ValueError('Choose a block to delete.')
        discard_block(block, prefs, now)
        return JsonResponse({'ok': True})
    if pk and block.session_set.exclude(status='cancelled').exists():
        raise Conflict('A tracked reservation must be edited through Cleanup mode.')
    if block.goal_plan_id:
        raise Conflict('Use the planning dialog to change this reservation.')
    block.date = parse_day(data["date"])
    block.timezone = prefs.timezone
    block.start, block.end = clock(data["start"]), clock(data["end"])
    block.kind = data.get("kind")
    block.title = text(data, "title", 200)
    block.fixed = True
    if block.kind not in ["meeting", "work", "break"] or not block.title:
        raise ValueError("Choose meeting, work, or break and give it a name.")
    if block.start >= block.end:
        raise ValueError("End time must be later than start time on the same day.")
    start, end = block_bounds(block, prefs)
    if end - start > timedelta(hours=12):
        raise ValueError("Blocks can be at most 12 hours long.")
    materialize(request.user, block.date, block.date, calendar_day(prefs, now))
    check_room(request.user, prefs, start, end, pk, kind=block.kind)
    if block.kind != "work" and start >= now:
        fit_focus_before(active, prefs, now, start)
    sessions = (
        Session.objects.filter(user=request.user)
        .exclude(status="cancelled")
        .filter(started_at__lt=end)
    )
    for session in sessions.filter(
        Q(status__in=["running", "paused"])
        | Q(date__gte=block.date - timedelta(days=1), date__lte=block.date)
    ):
        session_end = session.ended_at or (
            now + timedelta(seconds=session.remaining_seconds)
            if session.status == "paused"
            else session.deadline
        )
        if block.kind != "work" and session_end > start:
            raise Conflict("This block overlaps time already tracked. Choose a later start.")
    block.save()
    if data.get("repeat") and not pk:
        repeat = data["repeat"]
        if not isinstance(repeat, dict):
            raise ValueError("Invalid repeat schedule.")
        template = BlockTemplate(
            user=request.user,
            title=block.title,
            kind=block.kind,
            timezone=block.timezone,
            start=block.start,
            end=block.end,
            weekday=block.date.weekday(),
            frequency=repeat.get("frequency", "weekly"),
            weekdays=planning.weekdays(repeat.get("weekdays", list(range(7)))) if repeat.get("frequency") == "daily" else list(range(7)),
            interval_weeks=integer(repeat, "interval_weeks", 1, 12),
            anchor_date=block.date,
            effective_from=max(block.date, calendar_day(prefs, now) + timedelta(days=1)),
        )
        if template.frequency not in ["daily", "weekly"]:
            raise ValueError("Choose a daily or weekly schedule.")
        validate_template(template, calendar_day(prefs, now), block.id)
        template.save()
        block.template, block.occurrence_date = template, block.date
        block.fixed = block.date <= calendar_day(prefs, now)
        block.save()
    return JsonResponse({"id": block.id})


@api(["GET", "POST"])
def recurrences(request, data, prefs, now, active, pk=None):
    today = calendar_day(prefs, now)
    if request.method == "POST":
        template = (
            BlockTemplate.objects.get(user=request.user, id=pk)
            if pk
            else BlockTemplate(user=request.user, timezone=prefs.timezone)
        )
        if data.get("action") == "delete":
            if not pk:
                raise ValueError("Choose a schedule to delete.")
            template.active = False
            template.save(update_fields=["active"])
            rebuild_future(template, today)
        else:
            template.title = text(data, "title", 200)
            template.kind = data["kind"]
            template.start, template.end = clock(data["start"]), clock(data["end"])
            template.frequency = data.get("frequency", "weekly")
            template.weekdays = planning.weekdays(data.get("weekdays", template.weekdays or list(range(7)))) if template.frequency == "daily" else list(range(7))
            template.weekday = integer(data, "weekday", 0, 6)
            template.interval_weeks = integer(data, "interval_weeks", 1, 12)
            template.anchor_date = parse_day(data["anchor_date"])
            if template.frequency == "weekly":
                template.anchor_date += timedelta(
                    days=template.weekday - template.anchor_date.weekday()
                )
            template.effective_from = (
                today + timedelta(days=1)
                if pk
                else max(today + timedelta(days=1), template.anchor_date)
            )
            if (
                not template.title
                or template.frequency not in ["daily", "weekly"]
                or template.kind not in ["meeting", "work", "break"]
                or template.start >= template.end
            ):
                raise ValueError("Choose a title, type, and valid time range.")
            if (
                instant(template.anchor_date, template.end, prefs)
                - instant(template.anchor_date, template.start, prefs)
            ).total_seconds() > 43200:
                raise ValueError("Blocks can be at most 12 hours long.")
            validate_template(template, today)
            template.save()
            rebuild_future(template, today)
    return JsonResponse(
        {
            "templates": [
                {
                    "id": t.id,
                    "title": t.title,
                    "kind": t.kind,
                    "start": str(t.start)[:5],
                    "end": str(t.end)[:5],
                    "weekday": t.weekday,
                    "frequency": t.frequency,
                    "weekdays": t.weekdays,
                    "interval_weeks": t.interval_weeks,
                    "anchor_date": t.anchor_date.isoformat(),
                    "effective_from": t.effective_from.isoformat(),
                    "timezone": t.timezone,
                }
                for t in BlockTemplate.objects.filter(user=request.user, active=True).order_by(
                    "weekday", "start"
                )
            ]
        }
    )


@api(["GET", "POST"])
def period_goals(request, data, prefs, now, active):
    source = request.GET if request.method == "GET" else data
    period = source.get("period")
    if period not in (*planning.PERIODS, "day"):
        raise ValueError("Choose week, month, or quarter goals.")
    day = period_date(period, parse_day(source["date"]))
    if request.method == "POST":
        goal, _ = PeriodGoal.objects.get_or_create(user=request.user, period=period, date=day)
        action = data.get("action", "save")
        if action == "save":
            if period == "day":
                raise ValueError("Daily reviews are saved as notes.")
            value = text(data, "text", 10000)
            if not value:
                raise ValueError("Enter goals before saving, or choose Later.")
            goal.text = value
            goal.save(update_fields=["text", "updated_at"])
        elif action == "reserve":
            block_day = parse_day(data["reservation_date"])
            start = instant(block_day, clock(data["start"]), prefs)
            if start < now:
                raise ValueError("Choose a future time for the planning pomo.")
            minutes = integer(data, "minutes", 1, 180)
            planning.book(goal, prefs, start, start + timedelta(minutes=minutes))
            goal.reservation_skipped = False
            goal.reservation_needs_choice = False
            goal.save(update_fields=["reservation_skipped", "reservation_needs_choice"])
        elif action == "remove_reservation":
            block = Block.objects.filter(goal_plan=goal, deleted=False).first()
            if block and block.session_set.exclude(status="cancelled").exists():
                raise Conflict("This planning pomo has already been tracked.")
            if block:
                block.deleted = True
                block.save(update_fields=["deleted"])
            goal.reservation_skipped = True
            goal.save(update_fields=["reservation_skipped"])
        else:
            raise ValueError("Unknown planning action.")
    return JsonResponse(planning.goal_detail(request.user, prefs, now, period, day))


@api(["GET", "POST"])
def planning_settings(request, data, prefs, now, active):
    if request.method == "POST":
        workdays = planning.weekdays(data.get("workdays"))
        rules = data.get("rules")
        if not isinstance(rules, list) or len(rules) != 3 or {r.get("period") for r in rules if isinstance(r, dict)} != set(planning.PERIODS):
            raise ValueError("Configure one rule each for week, month, and quarter.")
        for row in rules:
            if type(row.get("enabled")) is not bool or row.get("trigger_mode") not in ["last_workday", "day"]:
                raise ValueError("Choose whether and when advance planning is enabled.")
            values = {"enabled": row["enabled"], "weekday": integer(row, "weekday", 0, 6),
                      "trigger_mode": row["trigger_mode"], "day_of_month": integer(row, "day_of_month", 1, 31),
                      "time": clock(row["time"]), "minutes": integer(row, "minutes", 1, 180)}
            PlanningRule.objects.update_or_create(user=request.user, period=row["period"], defaults=values)
        if "daily_review_enabled" in data:
            if type(data["daily_review_enabled"]) is not bool:
                raise ValueError("Choose whether daily reviews are enabled.")
            prefs.daily_review_enabled = data["daily_review_enabled"]
            prefs.daily_review_minutes = integer(data, "daily_review_minutes", 1, 180)
        prefs.planning_workdays = workdays
        prefs.save(update_fields=["planning_workdays", "daily_review_enabled", "daily_review_minutes"])
        for block in Block.objects.filter(user=request.user, kind="planning", planning_auto=True, deleted=False,
                                          date__gte=calendar_day(prefs, now)).exclude(goal_plan__period="day"):
            if block_bounds(block, prefs)[0] >= now and not block.session_set.exclude(status="cancelled").exists():
                block.deleted = True
                block.save(update_fields=["deleted"])
        PeriodGoal.objects.filter(user=request.user, period__in=planning.PERIODS, date__gte=period_date("quarter", local_day(prefs, now))).update(reservation_needs_choice=False)
        planning.ensure_reservations(request.user, prefs, now)
    reviews.ensure_daily(request.user, prefs, now)
    return JsonResponse({"daily_review_enabled": prefs.daily_review_enabled, "daily_review_minutes": prefs.daily_review_minutes, "workdays": prefs.planning_workdays, "rules": [
        {"period": period, "enabled": rule.enabled, "weekday": rule.weekday, "trigger_mode": rule.trigger_mode,
         "day_of_month": rule.day_of_month, "time": str(rule.time)[:5], "minutes": rule.minutes}
        for period in ["week", "month", "quarter"] for rule in [planning.rule_for(request.user, period)]]})


@api(["GET", "POST"])
def notes(request, data, prefs, now, active):
    source = request.GET if request.method == "GET" else data
    period = source.get("period", "day")
    day = period_date(period, parse_day(source["date"]))
    if request.method == "POST":
        value = text(data, "text", 10000)
        Note.objects.update_or_create(
            user=request.user, period=period, date=day, defaults={"text": value}
        )
    note = Note.objects.filter(user=request.user, period=period, date=day).first()
    return JsonResponse(
        {"text": note.text if note else "", "date": day.isoformat(), "period": period}
    )


@api(["POST"])
def settings_save(request, data, prefs, now, active):
    zone = text(data, "timezone", 64)
    ZoneInfo(zone)
    start, end = clock(data["day_start"]), clock(data["day_end"])
    if start >= end:
        raise ValueError("Workday end must be after its start.")
    if zone != prefs.timezone and (
        active
        or Block.objects.filter(
            user=request.user, date__gte=local_day(prefs, now), deleted=False
        ).exists()
        or BlockTemplate.objects.filter(user=request.user, active=True).exists()
    ):
        raise Conflict("Finish your timer and remove upcoming blocks before changing timezone.")
    prefs.timezone, prefs.day_start, prefs.day_end = zone, start, end
    prefs.day_rollover = clock(data.get("day_rollover", str(prefs.day_rollover)))
    instant(local_day(prefs, now), start, prefs)
    instant(local_day(prefs, now), end, prefs)
    for field, low, high in [
        ("focus_minutes", 5, 120),
        ("short_break", 1, 60),
        ("long_break", 1, 120),
        ("long_every", 1, 12),
    ]:
        setattr(prefs, field, integer(data, field, low, high))
    prefs.save()
    reviews.ensure_daily(request.user, prefs, now)
    return JsonResponse({"ok": True})


@api(["GET"])
def period_review(request, data, prefs, now, active):
    return JsonResponse(reviews.detail(request.user, prefs, now, request.GET.get("period", "day"), parse_day(request.GET["date"])))
