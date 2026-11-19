"""Dates affichées : la base stocke en UTC, l'écran affiche l'heure locale."""
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    LOCAL = ZoneInfo("Africa/Douala")
except Exception:  # tzdata absent (Windows) : Douala = UTC+1 toute l'année
    LOCAL = timezone(timedelta(hours=1))


def to_local(d):
    return d.replace(tzinfo=timezone.utc).astimezone(LOCAL)


def relative(d):
    """« Aujourd'hui, 08:52 » / « Hier, 21:14 » / « 28/10/2026 » ; « — » si vide."""
    if not d:
        return "—"
    local, today = to_local(d), datetime.now(LOCAL).date()
    if local.date() == today:
        return f"Aujourd'hui, {local:%H:%M}"
    if local.date() == today - timedelta(days=1):
        return f"Hier, {local:%H:%M}"
    return f"{local:%d/%m/%Y}"


def full(d):
    """« 03/11/2026 09:42 » en heure locale ; « — » si vide."""
    return f"{to_local(d):%d/%m/%Y %H:%M}" if d else "—"
