export const strategies = {momentum: 'Momentum', always_long: 'Always long', flat: 'Flat'};
export const money = new Intl.NumberFormat('en', {minimumFractionDigits: 2, maximumFractionDigits: 2});

export function reportUrl(file, run) {
  return '/reports/' + file + '?run=' + encodeURIComponent(run);
}

export async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed.');
  return data;
}
