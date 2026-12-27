import type { TFunction } from 'i18next';

const KEY: Readonly<Record<string, string>> = {
  Periventricular: 'magnims.periventricular',
  Juxtacortical: 'magnims.juxtacortical',
  Infratentorial: 'magnims.infratentorial',
  'Deep White Matter': 'magnims.deepWhiteMatter',
};

/**
 * RC-166 (PRB-044) - the name of a lesion region in the language of the screen. The server and the stored labels name the
 * regions in English; a component that carries two is named "A + B". Any other name (a label that a person wrote) is shown
 * as it is.
 */
export function regionText(t: TFunction, name: string): string {
  return name.split(' + ').map((part) => (KEY[part] ? t(KEY[part], part) : part)).join(' + ');
}
