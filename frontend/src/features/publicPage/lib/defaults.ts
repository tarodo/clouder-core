/** What the forms start with. The content was approved with the page's design. */
import type { PublicPageSettings, ThemeSlot } from './types';

export const twoDigits = (n: number) => String(n).padStart(2, '0');

export const defaultTitles = (n: number) => ({
  title_ru: `В поисках дропа, выпуск ${twoDigits(n)}`,
  title_en: `In Search of the Drop ${twoDigits(n)}`,
});

/** Today where the owner is, not in UTC. */
export function today(now = new Date()): string {
  return `${now.getFullYear()}-${twoDigits(now.getMonth() + 1)}-${twoDigits(now.getDate())}`;
}

const STARTING_THEMES: Omit<ThemeSlot, 'playlist_id'>[] = [
  {
    name: 'Red Shift',
    color: '#ff4527',
    description: {
      ru: 'Нейрофанк, jump up и dancefloor. Дропы, после которых перематываешь трек назад.',
      en: 'Neurofunk, jump up and dancefloor. Drops that make me rewind the track.',
    },
  },
  {
    name: 'Cloud Drift',
    color: '#7fd0ff',
    description: {
      ru: 'Тёплый liquid с соулом, джазом и лёгкой грустью. С него я бы начал сет на закате.',
      en: 'Warm liquid with soul, jazz and a little melancholy. Where my sunset set would start.',
    },
  },
  {
    name: 'Deep Mist',
    color: '#8fb8a2',
    description: {
      ru: 'Тёмный минимал и гипнотичные роллеры. Для ночной дороги и наушников.',
      en: 'Dark minimal and hypnotic rollers. For late-night drives and headphones.',
    },
  },
];

/** Settings before the first save: each theme takes the master playlist with its name. */
export function startingSettings(masters: { id: string; name: string }[]): PublicPageSettings {
  return {
    avatar: null,
    tagline: { ru: 'Лучший DnB недели', en: 'The best DnB of the week' },
    socials: {},
    themes: STARTING_THEMES.map((theme) => {
      const master = masters.find((m) => m.name.toLowerCase().includes(theme.name.toLowerCase()));
      return master ? { ...theme, playlist_id: master.id } : null;
    }),
  };
}
