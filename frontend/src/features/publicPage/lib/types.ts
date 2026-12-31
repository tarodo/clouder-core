import type { components } from '../../../api/schema';

type Schemas = components['schemas'];

export type PublicPageState = Schemas['PublicPageState'];
export type PublicPageSettings = Schemas['PublicPageSettingsIn'];
export type PublicPageEpisode = Schemas['PublicPageEpisode'];
export type EpisodeBody = Schemas['EpisodeIn'];
export type PublicPageLine = Schemas['PublicPageLine'];
// Without `ru` the text stays as it is; the generated type makes defaults required.
export type PageLineBody = Pick<Schemas['PublicPageLineIn'], 'hidden'> &
  Partial<Schemas['PublicPageLineIn']>;
export type ThemeSlot = Schemas['ThemeIn'];
export type Issue = Schemas['PublicPageIssues'][number];

export interface PreviewResult {
  url: string;
  problems: Issue[];
  warnings: Issue[];
}

export interface PublishPageResult {
  url: string;
  warnings: Issue[];
  last_published_at: string;
}
