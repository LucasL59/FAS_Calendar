/**
 * 鍵盤快捷鍵 Hook
 * 提供 Google 日曆風格的快捷鍵支援
 */

import { useEffect, useCallback } from 'react';
import type { CalendarApi } from '@fullcalendar/core';

export const KEYBOARD_SHORTCUTS = [
  { key: 'T', description: '回到今天' },
  { key: 'M', description: '切換月視圖' },
  { key: 'W', description: '切換週視圖' },
  { key: 'D', description: '切換日視圖' },
  { key: 'A', description: '切換列表視圖' },
  { key: '←', description: '上一個時間範圍' },
  { key: '→', description: '下一個時間範圍' },
  { key: '[', description: '切換側邊欄' },
  { key: 'F', description: '開啟空檔查詢' },
  { key: '/', description: '聚焦搜尋框' },
  { key: '?', description: '顯示快捷鍵說明' },
  { key: 'Esc', description: '關閉彈窗 / 取消焦點' },
] as const;

interface KeyboardShortcutsOptions {
  calendarApi: CalendarApi | null;
  onViewChange: (view: 'dayGridMonth' | 'timeGridWeek' | 'timeGridDay' | 'listWeek') => void;
  onToggleSidebar?: () => void;
  onOpenAvailabilityFinder?: () => void;
  onFocusSearch?: () => void;
  onOpenKeyboardHelp?: () => void;
  enabled?: boolean;
}

/**
 * 快捷鍵說明與說明彈窗共用 KEYBOARD_SHORTCUTS 定義。
 */
export function useKeyboardShortcuts({
  calendarApi,
  onViewChange,
  onToggleSidebar,
  onOpenAvailabilityFinder,
  onFocusSearch,
  onOpenKeyboardHelp,
  enabled = true,
}: KeyboardShortcutsOptions) {
  const handleKeyDown = useCallback(
    (event: KeyboardEvent) => {
      // 忽略在輸入框中的按鍵
      const target = event.target as HTMLElement;
      if (
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.isContentEditable
      ) {
        // 只有 Escape 可以在輸入框中觸發（用於清除焦點）
        if (event.key === 'Escape') {
          target.blur();
        }
        return;
      }

      // 忽略有修飾鍵的組合（Ctrl/Cmd/Alt）
      if (event.ctrlKey || event.metaKey || event.altKey) {
        return;
      }

      switch (event.key.toLowerCase()) {
        case 't':
          // 回到今天
          event.preventDefault();
          calendarApi?.today();
          break;

        case 'm':
          // 月視圖
          event.preventDefault();
          onViewChange('dayGridMonth');
          break;

        case 'w':
          // 週視圖
          event.preventDefault();
          onViewChange('timeGridWeek');
          break;

        case 'd':
          // 日視圖
          event.preventDefault();
          onViewChange('timeGridDay');
          break;

        case 'a':
          // 列表視圖
          event.preventDefault();
          onViewChange('listWeek');
          break;

        case 'arrowleft':
          // 上一個時間範圍
          event.preventDefault();
          calendarApi?.prev();
          break;

        case 'arrowright':
          // 下一個時間範圍
          event.preventDefault();
          calendarApi?.next();
          break;

        case '[':
          // 切換側邊欄
          event.preventDefault();
          onToggleSidebar?.();
          break;

        case 'f':
          // 開啟空檔查詢
          event.preventDefault();
          onOpenAvailabilityFinder?.();
          break;

        case '/':
          // 聚焦搜尋框
          event.preventDefault();
          onFocusSearch?.();
          break;

        case '?':
          // 顯示快捷鍵說明
          event.preventDefault();
          onOpenKeyboardHelp?.();
          break;

        default:
          break;
      }
    },
    [calendarApi, onViewChange, onToggleSidebar, onOpenAvailabilityFinder, onFocusSearch, onOpenKeyboardHelp]
  );

  useEffect(() => {
    if (!enabled) return;

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [enabled, handleKeyDown]);
}

export default useKeyboardShortcuts;
