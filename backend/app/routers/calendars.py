"""行事曆 API 路由"""

from datetime import datetime, timedelta, tzinfo
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger

from ..config import Settings, get_settings, split_csv
from ..models import (
    AvailabilityResponse,
    AvailabilitySlot,
    CalendarEvent,
    CalendarEventResponse,
    SyncStatus,
    UserInfo,
)
from ..services import CacheService, GraphService, SyncService, OnCallService

router = APIRouter(prefix="/api", tags=["calendars"])

# 全域服務實例 (將在 main.py 中初始化)
_graph_service: Optional[GraphService] = None
_cache_service: Optional[CacheService] = None
_sync_service: Optional[SyncService] = None
_oncall_service: Optional[OnCallService] = None


def init_services(
    graph_service: GraphService,
    cache_service: CacheService,
    sync_service: SyncService,
    oncall_service: OnCallService,
) -> None:
    """初始化服務實例"""
    global _graph_service, _cache_service, _sync_service, _oncall_service
    _graph_service = graph_service
    _cache_service = cache_service
    _sync_service = sync_service
    _oncall_service = oncall_service


def _to_local_naive(dt: datetime, tz: tzinfo) -> datetime:
    """將時間轉為設定時區後去除 tzinfo，確保使用設定時區比較"""
    if dt.tzinfo is None:
        localized = dt.replace(tzinfo=tz)
    else:
        localized = dt.astimezone(tz)
    return localized.replace(tzinfo=None)


def _fallback_users(user_emails: List[str]) -> List[UserInfo]:
    return [
        UserInfo(email=email, display_name=email.split("@")[0], color="#3174ad")
        for email in user_emails
    ]


def _users_with_fallback(user_emails: List[str], cached_users: List[UserInfo]) -> List[UserInfo]:
    """以快取使用者為主，缺少的補上信箱前綴與預設顏色"""
    cached_by_email = {user.email.lower(): user for user in cached_users}
    return [
        cached_by_email.get(user.email.lower(), user)
        for user in _fallback_users(user_emails)
    ]


def _resolve_user_emails(users: Optional[str], settings: Settings) -> List[str]:
    """解析 users 查詢參數；未提供時使用設定的使用者清單"""
    if users:
        return split_csv(users)
    return settings.user_email_list


def _require_service(service, name: str):
    """服務未初始化時回傳 500，否則回傳服務本身"""
    if service is None:
        raise HTTPException(status_code=500, detail=f"{name} 服務未初始化")
    return service


def get_graph_service() -> GraphService:
    """取得 Graph 服務"""
    return _require_service(_graph_service, "Graph")


def get_cache_service() -> CacheService:
    """取得快取服務"""
    return _require_service(_cache_service, "快取")


def get_sync_service() -> SyncService:
    """取得同步服務"""
    return _require_service(_sync_service, "同步")


def get_oncall_service() -> OnCallService:
    """取得值班服務"""
    return _require_service(_oncall_service, "值班")


@router.get("/calendars/events", response_model=CalendarEventResponse)
async def get_events(
    start: Optional[datetime] = Query(None, description="開始日期"),
    end: Optional[datetime] = Query(None, description="結束日期"),
    users: Optional[str] = Query(None, description="使用者信箱 (逗號分隔)，留空則取得所有人"),
    settings: Settings = Depends(get_settings),
    cache_service: CacheService = Depends(get_cache_service),
    oncall_service: OnCallService = Depends(get_oncall_service),
):
    """取得行事曆事件"""
    user_emails = _resolve_user_emails(users, settings)

    if not user_emails:
        return CalendarEventResponse(
            lastSync=cache_service.last_sync,
            calendars={},
            users=[],
        )

    calendars = cache_service.get_all_calendars(user_emails)
    user_infos = cache_service.get_users(user_emails)

    tz = settings.timezone_info
    start_naive = _to_local_naive(start, tz) if start else None
    end_naive = _to_local_naive(end, tz) if end else None

    def in_range(event: CalendarEvent) -> bool:
        """檢查事件是否在查詢範圍內"""
        event_start = _to_local_naive(event.start.date_time, tz)
        event_end = _to_local_naive(event.end.date_time, tz)
        if start_naive and event_end < start_naive:
            return False
        if end_naive and event_start > end_naive:
            return False
        return True

    response_users = user_infos
    empty_cache = not calendars

    # 如果行事曆快取為空，回傳空行事曆 (等待同步)，但保留已知使用者與值班行程
    if empty_cache:
        response_users = _users_with_fallback(user_emails, user_infos)
        calendars = {email: [] for email in user_emails}

    oncall_events = oncall_service.get_all_events(response_users)

    # 篩選日期範圍
    if start or end:
        calendars = {
            email: [e for e in events if in_range(e)]
            for email, events in calendars.items()
        }
        oncall_events = [e for e in oncall_events if in_range(e)]

    if empty_cache:
        logger.warning("快取為空，請等待同步完成")

    return CalendarEventResponse(
        lastSync=None if empty_cache else cache_service.last_sync,
        calendars=calendars,
        users=response_users,
        oncallEvents=oncall_events,
    )


@router.get("/calendars/oncall", response_model=List[CalendarEvent])
async def get_oncall(
    year: Optional[int] = Query(None, description="年份 (YYYY)"),
    month: Optional[int] = Query(None, ge=1, le=12, description="月份 (1-12)"),
    settings: Settings = Depends(get_settings),
    cache_service: CacheService = Depends(get_cache_service),
    oncall_service: OnCallService = Depends(get_oncall_service),
):
    """取得值班行程，預設回傳所有月份，若提供年+月則只回傳單一月份"""

    if year is not None and month is None:
        raise HTTPException(status_code=400, detail="請同時提供年份與月份，或全部留空")

    user_emails = settings.user_email_list
    user_infos = cache_service.get_users(user_emails)
    if not user_infos:
        user_infos = _fallback_users(user_emails)

    if year is not None and month is not None:
        return oncall_service.get_oncall_events(year, month, user_infos)

    return oncall_service.get_all_events(user_infos)


@router.get("/calendars/availability", response_model=AvailabilityResponse)
async def get_availability(
    start: datetime = Query(..., description="開始日期"),
    end: datetime = Query(..., description="結束日期"),
    duration: int = Query(60, description="會議時長 (分鐘)"),
    users: Optional[str] = Query(None, description="使用者信箱 (逗號分隔)"),
    work_start_hour: int = 9,
    work_end_hour: int = 18,
    settings: Settings = Depends(get_settings),
    cache_service: CacheService = Depends(get_cache_service),
    oncall_service: OnCallService = Depends(get_oncall_service),
):
    """查詢空檔時段：找出所有指定使用者都有空的時段"""
    if not (0 <= work_start_hour <= 23) or not (1 <= work_end_hour <= 24):
        raise HTTPException(status_code=400, detail="工作時間必須介於 00:00 與 24:00 之間")
    if work_start_hour >= work_end_hour:
        raise HTTPException(status_code=400, detail="工作開始時間必須早於結束時間")

    try:
        tz = settings.timezone_info
        start_naive = _to_local_naive(start, tz)
        end_naive = _to_local_naive(end, tz)

        if start_naive >= end_naive:
            raise HTTPException(status_code=400, detail="開始日期必須早於結束日期")

        user_emails = _resolve_user_emails(users, settings)

        if not user_emails:
            return AvailabilityResponse(slots=[], checkedUsers=[])

        calendars = cache_service.get_all_calendars(user_emails)
        checked_emails = [email for email in user_emails if email in calendars]

        if len(checked_emails) != len(user_emails):
            return AvailabilityResponse(slots=[], checkedUsers=checked_emails)

        selected_emails = {email.lower() for email in user_emails}
        user_infos = cache_service.get_users(user_emails)
        response_users = _users_with_fallback(user_emails, user_infos)
        oncall_events = [
            event
            for event in oncall_service.get_all_events(response_users)
            if event.user_email.lower() in selected_emails
        ]

        # 收集所有忙碌時段 (含值班行程)
        busy_slots: List[tuple] = []
        event_groups = list(calendars.values()) + [oncall_events]
        for events in event_groups:
            for event in events:
                # 只考慮忙碌和暫定的事件
                if event.show_as in ["busy", "tentative", "oof"]:
                    # 確保 datetime 是 naive (無 timezone)
                    event_start = event.start.date_time.replace(tzinfo=None)
                    event_end = event.end.date_time.replace(tzinfo=None)

                    # 確保在查詢範圍內
                    if event_end > start_naive and event_start < end_naive:
                        busy_slots.append((max(event_start, start_naive), min(event_end, end_naive)))

        # 合併重疊的忙碌時段
        busy_slots.sort(key=lambda x: x[0])
        merged_busy: List[tuple] = []
        for slot_start, slot_end in busy_slots:
            if merged_busy and slot_start <= merged_busy[-1][1]:
                # 與前一個時段重疊，合併
                merged_busy[-1] = (merged_busy[-1][0], max(merged_busy[-1][1], slot_end))
            else:
                merged_busy.append((slot_start, slot_end))

        # 找出空檔時段
        available_slots: List[AvailabilitySlot] = []
        duration_delta = timedelta(minutes=duration)

        def _at_clock(day: datetime, hour: int) -> datetime:
            """取得指定日期的整點時刻，24:00 會正規化為隔日 00:00"""
            return day.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
                hours=hour
            )

        current = start_naive

        # 起點早於現在時改從下一個 30 分鐘刻度開始，避免回傳已過去時段
        now_naive = datetime.now(tz).replace(tzinfo=None)
        if current < now_naive:
            current = now_naive.replace(second=0, microsecond=0) + timedelta(
                minutes=30 - now_naive.minute % 30
            )

        busy_index = 0

        while current < end_naive:
            # 跳過非工作時間
            if current.hour < work_start_hour:
                current = _at_clock(current, work_start_hour)
                continue
            if current.hour >= work_end_hour:
                current = _at_clock(current + timedelta(days=1), work_start_hour)
                continue

            # 跳過週末
            if current.weekday() >= 5:  # 週六=5, 週日=6
                current = _at_clock(current + timedelta(days=1), work_start_hour)
                continue

            while busy_index < len(merged_busy) and merged_busy[busy_index][1] <= current:
                busy_index += 1

            if busy_index < len(merged_busy) and merged_busy[busy_index][0] <= current:
                # 目前時間在忙碌時段內，跳到忙碌結束
                current = merged_busy[busy_index][1]
                continue

            slot_end = current + duration_delta

            # 確保不超過工作時間
            day_end = _at_clock(current, work_end_hour)
            if slot_end > day_end:
                current = _at_clock(current + timedelta(days=1), work_start_hour)
                continue

            if busy_index < len(merged_busy) and slot_end > merged_busy[busy_index][0]:
                current = merged_busy[busy_index][1]
                continue

            available_slots.append(AvailabilitySlot(
                start=current,
                end=slot_end,
                durationMinutes=duration,
            ))

            # 移動到下一個時段 (以 30 分鐘為單位)
            current = current + timedelta(minutes=30)

        return AvailabilityResponse(
            slots=available_slots,
            checkedUsers=checked_emails,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"查詢空檔時發生錯誤: {e}")
        raise HTTPException(status_code=500, detail=f"查詢空檔失敗: {str(e)}")


@router.get("/users", response_model=List[UserInfo])
async def get_users(
    settings: Settings = Depends(get_settings),
    cache_service: CacheService = Depends(get_cache_service),
):
    """取得使用者清單"""
    user_emails = settings.user_email_list
    users = cache_service.get_users(user_emails)

    # 如果快取為空，回傳基本資訊
    if not users:
        users = _fallback_users(user_emails)

    return users


@router.post("/sync")
async def trigger_sync(
    sync_service: SyncService = Depends(get_sync_service),
):
    """手動觸發同步"""
    if _cache_service and _cache_service.is_syncing:
        raise HTTPException(status_code=409, detail="同步正在進行中")

    success = await sync_service.sync_calendars()
    error = _cache_service.error_message if _cache_service else None

    if not success:
        raise HTTPException(status_code=500, detail=error or "同步失敗")
    if error:
        return {"message": error, "success": False}
    return {"message": "同步完成", "success": True}


@router.get("/sync/status", response_model=SyncStatus)
async def get_sync_status(
    settings: Settings = Depends(get_settings),
    cache_service: CacheService = Depends(get_cache_service),
):
    """取得同步狀態"""
    return SyncStatus(
        lastSync=cache_service.last_sync,
        nextSync=cache_service.next_sync,
        isSyncing=cache_service.is_syncing,
        syncIntervalMinutes=settings.sync_interval_minutes,
        totalEvents=cache_service.get_total_events(),
        totalUsers=cache_service.get_total_users(),
        errorMessage=cache_service.error_message,
    )


@router.get("/health")
async def health_check(
    settings: Settings = Depends(get_settings),
):
    """健康檢查"""
    return {
        "status": "healthy",
        "azure_configured": settings.is_azure_configured,
        "user_count": len(settings.user_email_list),
        "timestamp": datetime.now().isoformat(),
    }
