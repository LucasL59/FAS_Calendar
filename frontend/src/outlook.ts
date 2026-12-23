const OUTLOOK_COMPOSE_URL = 'https://outlook.office.com/calendar/0/deeplink/compose';

interface OutlookComposeOptions {
  subject?: string;
  start?: Date;
  end?: Date;
  location?: string;
}

export function buildOutlookComposeUrl({
  subject,
  start,
  end,
  location,
}: OutlookComposeOptions = {}) {
  const params = new URLSearchParams();
  if (subject !== undefined) {
    params.set('subject', subject);
  }
  if (start) {
    params.set('startdt', start.toISOString());
  }
  if (end) {
    params.set('enddt', end.toISOString());
  }
  if (location !== undefined) {
    params.set('location', location);
  }

  const query = params.toString();
  return query ? `${OUTLOOK_COMPOSE_URL}?${query}` : OUTLOOK_COMPOSE_URL;
}

export function openOutlookCompose(start?: Date, end?: Date) {
  window.open(buildOutlookComposeUrl({ start, end }), '_blank', 'noopener,noreferrer');
}
