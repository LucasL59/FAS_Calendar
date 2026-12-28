/**
 * 事件詳情彈窗元件
 */

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { X, MapPin, Clock, User, ExternalLink, Copy, Check } from 'lucide-react';
import { format } from 'date-fns';
import { zhTW } from 'date-fns/locale';
import { buildOutlookComposeUrl } from '../outlook';
import type { CalendarEvent, EventAnchorRect } from '../types/calendar';
import { getAdaptiveTextColor } from './CalendarView';

interface EventDetailModalProps {
  event: CalendarEvent | null;
  onClose: () => void;
  highlightColor?: string;
  anchorRect?: EventAnchorRect | null;
}

// 狀態對照表
const showAsLabels: Record<string, string> = {
  free: '空閒',
  tentative: '暫定',
  busy: '忙碌',
  oof: '外出',
  workingElsewhere: '在其他地方工作',
  unknown: '未知',
};

// 全天事件的日期以事件本身的時區為準：直接取字串裡的年月日，不經瀏覽器時區換算，
// 否則在其他時區開啟會差一天。固定用中午，避開日光節約切換時不存在的午夜
function getAllDayDate(dateTime: string, dayOffset = 0): Date {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(dateTime);
  if (!match) return new Date(NaN);
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]) + dayOffset, 12);
}

// Graph 全天事件的結束時間是隔天 00:00（不含當天），往前推一天才是顯示的結束日；
// 若結束不在午夜（例如資料不完整），維持原日期不調整
function getAllDayDisplayEnd(dateTime: string): Date {
  const endsAtMidnight = /^\d{4}-\d{2}-\d{2}(?:T00:00(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/.test(dateTime);
  return getAllDayDate(dateTime, endsAtMidnight ? -1 : 0);
}

// 全天事件只有跨日才需要顯示成起訖「日期區間」
function isMultiDayAllDay(start: Date, displayEnd: Date): boolean {
  return displayEnd.getTime() > start.getTime();
}

// 格式化日期，失敗時回傳原始字串
function formatDateOr(date: Date, pattern: string, fallback: string): string {
  try {
    return format(date, pattern, { locale: zhTW });
  } catch {
    return fallback;
  }
}

export function EventDetailModal({ event, onClose, highlightColor = '#1a73e8', anchorRect }: EventDetailModalProps) {
  const cardRef = useRef<HTMLDivElement>(null);
  const [cardSize, setCardSize] = useState<{ width: number; height: number }>({ width: 0, height: 0 });
  const [animateIn, setAnimateIn] = useState(false);
  const [copied, setCopied] = useState(false);
  const headerTextColor = getAdaptiveTextColor(highlightColor);
  const useDarkHeaderText = headerTextColor !== '#ffffff';

  // 複製事件資訊
  const handleCopy = async () => {
    if (!event) return;
    let timeText: string;
    if (event.isAllDay) {
      const start = getAllDayDate(event.start.dateTime);
      const end = getAllDayDisplayEnd(event.end.dateTime);
      const startStr = formatDateOr(start, 'yyyy/MM/dd', event.start.dateTime);
      timeText = isMultiDayAllDay(start, end)
        ? `${startStr} - ${formatDateOr(end, 'yyyy/MM/dd', event.end.dateTime)}`
        : startStr;
    } else {
      const startStr = format(new Date(event.start.dateTime), 'yyyy/MM/dd HH:mm', { locale: zhTW });
      const endStr = format(new Date(event.end.dateTime), 'yyyy/MM/dd HH:mm', { locale: zhTW });
      timeText = `${startStr} - ${endStr}`;
    }
    const text = `${event.subject}\n時間: ${timeText}\n人員: ${event.userName}${event.location?.displayName ? `\n地點: ${event.location.displayName}` : ''}`;
    
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      console.error('複製失敗:', err);
    }
  };

  // 生成 Outlook Web 連結
  const outlookWebUrl = useMemo(() => {
    if (!event) return null;
    // 使用 Outlook Web 的新增事件連結（方便使用者建立類似事件）
    const startDate = new Date(event.start.dateTime);
    const endDate = new Date(event.end.dateTime);
    return buildOutlookComposeUrl({
      subject: event.subject,
      start: startDate,
      end: endDate,
      location: event.location?.displayName || '',
    });
  }, [event]);

  useLayoutEffect(() => {
    if (!event) return;
    const updateSize = () => {
      if (cardRef.current) {
        setCardSize({
          width: cardRef.current.offsetWidth,
          height: cardRef.current.offsetHeight,
        });
      }
    };
    updateSize();
    window.addEventListener('resize', updateSize);
    return () => window.removeEventListener('resize', updateSize);
  }, [event]);

  useEffect(() => {
    if (event) {
      setAnimateIn(true);
      return;
    }
    setAnimateIn(false);
  }, [event]);

  useEffect(() => {
    if (!event) return;
    const handlePointerDown = (pointerEvent: PointerEvent) => {
      const target = pointerEvent.target as HTMLElement | null;
      if (!target) return;
      if (cardRef.current?.contains(target)) return;
      if (target.closest('.fc-daygrid-event')) return;
      if (target.closest('.custom-more-popover')) return;
      onClose();
    };
    window.addEventListener('pointerdown', handlePointerDown);
    return () => window.removeEventListener('pointerdown', handlePointerDown);
  }, [event, onClose]);

  useEffect(() => {
    if (!event) return;
    const handleKeyDown = (keyboardEvent: KeyboardEvent) => {
      if (keyboardEvent.key === 'Escape') {
        keyboardEvent.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [event, onClose]);

  const positionStyle = useMemo(() => {
    if (!event) return {};
    if (!anchorRect || typeof window === 'undefined') {
      return {
        top: '50%',
        left: '50%',
        transform: 'translate(-50%, -50%)',
      } as const;
    }

    const viewportPadding = 16;
    const gap = 12;
    const width = cardSize.width || 360;
    const height = cardSize.height || 320;
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;

    const roomRight = viewportWidth - anchorRect.right - viewportPadding;
    const roomLeft = anchorRect.left - viewportPadding;
    const canFitRight = roomRight >= width + gap;
    const canFitLeft = roomLeft >= width + gap;

    let left: number;
    if (canFitRight || (!canFitLeft && roomRight >= roomLeft)) {
      left = anchorRect.right + gap;
    } else {
      left = anchorRect.left - width - gap;
    }

    if (left < viewportPadding) {
      left = viewportPadding;
    } else if (left + width + viewportPadding > viewportWidth) {
      left = viewportWidth - width - viewportPadding;
    }

    let top = anchorRect.top;
    if (top + height + viewportPadding > viewportHeight) {
      top = viewportHeight - height - viewportPadding;
    }
    if (top < viewportPadding) {
      top = viewportPadding;
    }

    return {
      top,
      left,
    } as const;
  }, [anchorRect, cardSize, event]);

  if (!event) return null;

  // 格式化時間
  const formatDateTime = (dateString: string) => {
    try {
      return format(new Date(dateString), 'yyyy/MM/dd (EEEE) HH:mm', {
        locale: zhTW,
      });
    } catch {
      return dateString;
    }
  };

  // 全天事件只顯示日期，跨日時才需要結束日期
  const allDayStart = getAllDayDate(event.start.dateTime);
  const allDayEnd = getAllDayDisplayEnd(event.end.dateTime);
  const showAllDayRange = isMultiDayAllDay(allDayStart, allDayEnd);

  const isAnchored = Boolean(anchorRect);

  return (
    <div className="fixed inset-0 z-50 pointer-events-none">
      {/* 背景遮罩：僅在置中顯示，避免阻擋點擊其它事件 */}
      {!isAnchored && (
        <button
          type="button"
          className="absolute inset-0 bg-black/50 cursor-auto pointer-events-auto"
          onClick={onClose}
          aria-label="關閉事件詳細資訊"
        />
      )}

      {/* 彈窗內容 */}
      <div
        ref={cardRef}
        className={`absolute bg-white rounded-2xl shadow-2xl w-[min(360px,calc(100vw-32px))] overflow-hidden pointer-events-auto event-detail-card ${
          isAnchored ? 'origin-top-left anchored' : ''
        } ${animateIn ? 'opacity-100 translate-y-0' : 'opacity-0 translate-y-3'}`}
        style={positionStyle}
      >
        {/* 標題列 */}
        <div
          className="px-6 py-4"
          style={{ backgroundColor: highlightColor, color: headerTextColor }}
        >
          <div className="flex items-start justify-between">
            <h2 className="text-lg font-semibold pr-8">{event.subject}</h2>
            <button
              onClick={onClose}
              className={`p-1 rounded-lg transition-colors ${useDarkHeaderText ? 'hover:bg-black/10' : 'hover:bg-white/20'}`}
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* 內容 */}
        <div className="px-6 py-4 space-y-4">
          {/* 使用者 */}
          <div className="flex items-center gap-3 text-gray-700">
            <User className="w-5 h-5 text-gray-400 flex-shrink-0" />
            <div>
              <div className="font-medium">{event.userName}</div>
              <div className="text-sm text-gray-500">{event.userEmail}</div>
            </div>
          </div>

          {/* 時間 */}
          <div className="flex items-start gap-3 text-gray-700">
            <Clock className="w-5 h-5 text-gray-400 flex-shrink-0 mt-0.5" />
            <div>
              {event.isAllDay ? (
                <>
                  <div>{formatDateOr(allDayStart, 'yyyy/MM/dd (EEEE)', event.start.dateTime)}</div>
                  {showAllDayRange && (
                    <>
                      <div className="text-gray-400">至</div>
                      <div>{formatDateOr(allDayEnd, 'yyyy/MM/dd (EEEE)', event.end.dateTime)}</div>
                    </>
                  )}
                  <span className="inline-block mt-1 px-2 py-0.5 bg-gray-100 text-gray-600 text-xs rounded">
                    全天事件
                  </span>
                </>
              ) : (
                <>
                  <div>{formatDateTime(event.start.dateTime)}</div>
                  <div className="text-gray-400">至</div>
                  <div>{formatDateTime(event.end.dateTime)}</div>
                </>
              )}
            </div>
          </div>

          {/* 地點 */}
          {event.location?.displayName && (
            <div className="flex items-center gap-3 text-gray-700">
              <MapPin className="w-5 h-5 text-gray-400 flex-shrink-0" />
              <span>{event.location.displayName}</span>
            </div>
          )}

          {/* 狀態 */}
          <div className="flex items-center gap-3">
            <div
              className={`
                px-3 py-1 rounded-full text-sm font-medium
                ${event.showAs === 'busy' ? 'bg-red-100 text-red-700' : ''}
                ${event.showAs === 'tentative' ? 'bg-yellow-100 text-yellow-700' : ''}
                ${event.showAs === 'free' ? 'bg-green-100 text-green-700' : ''}
                ${event.showAs === 'oof' ? 'bg-purple-100 text-purple-700' : ''}
                ${event.showAs === 'workingElsewhere' ? 'bg-blue-100 text-blue-700' : ''}
                ${event.showAs === 'unknown' ? 'bg-gray-100 text-gray-700' : ''}
              `}
            >
              {showAsLabels[event.showAs] || event.showAs}
            </div>
          </div>
        </div>

        {/* 底部按鈕 */}
        <div className="px-5 py-3 bg-gray-50 dark:bg-gray-800/50 border-t border-gray-200 dark:border-gray-700">
          <div className="flex gap-2">
            {/* 複製按鈕 */}
            <button
              onClick={handleCopy}
              className="flex items-center justify-center gap-1.5 px-3 py-1.5 bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-300 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors text-sm"
              title="複製事件資訊"
            >
              {copied ? (
                <>
                  <Check className="w-3.5 h-3.5 text-green-600" />
                  <span className="text-green-600">已複製</span>
                </>
              ) : (
                <>
                  <Copy className="w-3.5 h-3.5" />
                  <span>複製</span>
                </>
              )}
            </button>

            {/* Outlook 連結 */}
            {outlookWebUrl && (
              <a
                href={outlookWebUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-center gap-1.5 px-3 py-1.5 bg-blue-500 text-white rounded-lg hover:bg-blue-600 transition-colors text-sm"
                title="在 Outlook 中建立類似事件"
              >
                <ExternalLink className="w-3.5 h-3.5" />
                <span>Outlook</span>
              </a>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default EventDetailModal;
