// 全天事件的日期以事件本身的時區為準：直接取字串裡的年月日，不經瀏覽器時區換算，
// 否則在其他時區開啟會差一天。固定用中午，避開日光節約切換時不存在的午夜
export function getAllDayDate(dateTime: string, dayOffset = 0): Date {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(dateTime);
  if (!match) return new Date(NaN);
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]) + dayOffset, 12);
}

// Graph 全天事件的結束時間是隔天 00:00（不含當天），往前推一天才是顯示的結束日；
// 若結束不在午夜（例如資料不完整），維持原日期不調整
export function getAllDayDisplayEnd(dateTime: string): Date {
  const endsAtMidnight = /^\d{4}-\d{2}-\d{2}(?:T00:00(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/.test(dateTime);
  return getAllDayDate(dateTime, endsAtMidnight ? -1 : 0);
}

// 事件本身時區的 YYYY-MM-DD
export function getAllDayDateString(dateTime: string): string {
  return dateTime.slice(0, 10);
}
