import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActionIcon,
  Anchor,
  Breadcrumbs,
  Button,
  Flex,
  Group,
  Menu,
  Stack,
  Text,
  TextInput,
  Tooltip,
  useMantineTheme,
} from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { modals } from '@mantine/modals';
import { notifications } from '@mantine/notifications';
import {
  IconBrandSpotify,
  IconBrandYoutube,
  IconDotsVertical,
  IconPlus,
  IconSearch,
} from '@tabler/icons-react';
import {
  Link,
  Navigate,
  Outlet,
  useMatch,
  useNavigate,
  useParams,
} from 'react-router';
import { useTranslation } from 'react-i18next';
import { ApiError } from '../../../api/error';
import { EmptyState } from '../../../components/EmptyState';
import { PageSkeleton } from '../../../components/PageSkeleton';
import { PageCrumbs } from '../../../components/PageCrumbs';
import { useIsAdmin } from '../../../auth/useIsAdmin';
import { EpisodeButton } from '../../publicPage/components/EpisodeButton';
import { usePublicPage } from '../../publicPage/hooks/usePublicPage';
import { twoDigits } from '../../publicPage/lib/defaults';
import { usePlayback } from '../../playback/usePlayback';
import type { PlaybackTrack } from '../../playback/lib/types';
import { usePlaylistDetail } from '../hooks/usePlaylistDetail';
import { usePlaylistTracks } from '../hooks/usePlaylistTracks';
import { usePatchPlaylist } from '../hooks/usePatchPlaylist';
import { useDeletePlaylist } from '../hooks/useDeletePlaylist';
import { useRemoveTrackFromPlaylist } from '../hooks/useRemoveTrackFromPlaylist';
import { useMovePlaylistTrack } from '../hooks/useMovePlaylistTrack';
import { usePlaylistPlayerQueue } from '../hooks/usePlaylistPlayerQueue';
import { PlaylistMetaPanel } from '../components/PlaylistMetaPanel';
import { PlaylistTracksList } from '../components/PlaylistTracksList';
import { PlaylistPlayerPanel } from '../components/PlaylistPlayerPanel';
import { PublishButton } from '../components/PublishButton';
import { PublishYtMusicButton } from '../components/PublishYtMusicButton';
import { CopyPlaylistButton } from '../components/CopyPlaylistButton';
import { DriftBadge } from '../components/DriftBadge';
import { MasterBadge } from '../components/MasterBadge';
import { MergeIntoMasterButton } from '../components/MergeIntoMasterButton';
import { AddTracksModal } from '../components/AddTracksModal';
import { ImportSpotifyModal } from '../components/ImportSpotifyModal';
import type { PlaylistTrack } from '../lib/playlistTypes';
import classes from './PlaylistDetailPage.module.css';

export function toPlaybackTrack(t: PlaylistTrack): PlaybackTrack {
  return {
    id: t.track_id,
    title: t.title,
    artists: t.artists.map((a) => a.name).join(', '),
    duration_ms: t.length_ms ?? 0,
    spotify_id: t.spotify_id,
    cover_url: t.cover_url ?? null,
    ai_verdict: t.ai_verdict,
  };
}

export type PlaylistDetailOutletContext = {
  items: PlaylistTrack[];
};

export function PlaylistDetailPage() {
  const { id } = useParams<{ id: string }>();
  if (!id) return <Navigate to="/playlists" replace />;
  return <PlaylistDetailPageInner id={id} />;
}

function PlaylistDetailPageInner({ id }: { id: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();

  const detailQ = usePlaylistDetail(id);
  const tracksQ = usePlaylistTracks(id);
  const patchMut = usePatchPlaylist(id);
  const deleteMut = useDeletePlaylist();
  const removeTrackMut = useRemoveTrackFromPlaylist();
  const { move } = useMovePlaylistTrack(id);
  const isAdmin = useIsAdmin();
  // Fails for an admin who doesn't own the page: then nothing about it is shown.
  const publicPage = usePublicPage(isAdmin && detailQ.data?.is_master === false).data;
  const episode = publicPage?.episodes.find((e) => e.playlist_id === id);
  const playback = usePlayback();
  const theme = useMantineTheme();
  const isDesktop = useMediaQuery(`(min-width: ${theme.breakpoints.md})`);
  // Mobile uses a fullscreen player route nested under this one. When the
  // nested /player route is active, render <Outlet> instead of the layout —
  // parent stays mounted so queue state survives navigation.
  const onPlayerSubpath = useMatch({ path: '/playlists/:id/player', end: false });

  const [search, setSearch] = useState('');
  const [addOpen, setAddOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  // Pre-warm SDK on mount so first play happens inside the user-gesture window.
  useEffect(() => {
    void playback.controls.prewarm();
  }, [playback.controls]);

  const tracks = useMemo(() => tracksQ.data?.items ?? [], [tracksQ.data?.items]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return tracks;
    return tracks.filter((tr) => tr.title.toLowerCase().includes(q));
  }, [tracks, search]);

  const playerTracks = useMemo<PlaybackTrack[]>(() => tracks.map(toPlaybackTrack), [tracks]);
  usePlaylistPlayerQueue(id, playerTracks);

  const onPlay = useCallback(
    (track: PlaylistTrack) => {
      if (!track.spotify_id) return;
      void playback.controls.prewarm();
      const queueIdx = playback.queue.tracks.findIndex((q) => q.id === track.track_id);
      if (queueIdx >= 0) {
        void playback.controls.play(queueIdx, undefined, 'playlist_player');
      } else {
        void playback.controls.play(undefined, toPlaybackTrack(track), 'playlist_player');
      }
      if (!isDesktop) {
        navigate(`/playlists/${id}/player`);
      }
    },
    [playback.controls, playback.queue.tracks, isDesktop, navigate, id],
  );

  async function handlePatch(input: {
    name?: string;
    description?: string | null;
    is_public?: boolean;
    status?: 'active' | 'completed';
  }) {
    try {
      await patchMut.mutateAsync(input);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        notifications.show({ message: t('playlists.errors.name_conflict'), color: 'red' });
      } else {
        notifications.show({ message: t('playlists.toast.generic_error'), color: 'red' });
      }
      throw err;
    }
  }

  async function handleRemoveTrack(track: PlaylistTrack) {
    try {
      await removeTrackMut.mutateAsync({ playlistId: id, trackId: track.track_id });
      notifications.show({ message: t('playlists.toast.track_removed'), color: 'green' });
    } catch {
      notifications.show({ message: t('playlists.toast.generic_error'), color: 'red' });
    }
  }

  function openDelete() {
    if (!detailQ.data) return;
    const p = detailQ.data;
    modals.openConfirmModal({
      title: t('playlists.detail.delete_cta'),
      children: (
        <Stack gap="xs">
          <Text>{p.name}</Text>
          {episode ? (
            <Text size="sm" c="dimmed">
              {t('public_page.episode.delete_playlist', { number: twoDigits(episode.number) })}
            </Text>
          ) : null}
        </Stack>
      ),
      labels: { confirm: t('playlists.detail.delete_cta'), cancel: t('playlists.form.cancel') },
      confirmProps: { color: 'red' },
      onConfirm: async () => {
        try {
          await deleteMut.mutateAsync(p.id);
          notifications.show({ message: t('playlists.toast.deleted'), color: 'green' });
          navigate('/playlists');
        } catch {
          notifications.show({ message: t('playlists.toast.generic_error'), color: 'red' });
        }
      },
    });
  }

  if (detailQ.isLoading) return <PageSkeleton breadcrumbs header="hero" rows={10} rowHeight={48} />;
  if (detailQ.isError) {
    if (detailQ.error instanceof ApiError && detailQ.error.status === 404) {
      return (
        <EmptyState
          title={t('errors.not_found')}
          body={
            <Anchor component={Link} to="/playlists">
              {t('playlists.detail.back_to_list')}
            </Anchor>
          }
        />
      );
    }
    return <EmptyState title={t('errors.unknown')} body={t('errors.server_error')} />;
  }
  if (!detailQ.data) return null;
  const playlist = detailQ.data;

  // When the nested /player route is active (mobile only), render just the
  // outlet — the queue + state above already includes the user's visible list,
  // so the player has the right context. Items are forwarded via outlet context
  // so the child page can pass them to PlaylistPlayerPanel for rich metadata lookup.
  if (onPlayerSubpath) {
    return <Outlet context={{ items: tracks } satisfies PlaylistDetailOutletContext} />;
  }

  // Shared playlist-wide controls — live above the player + list split.
  const controls = (
    <Group gap="sm" wrap="wrap">
      <Button leftSection={<IconPlus size={16} />} variant="light" onClick={() => setAddOpen(true)}>
        {t('playlists.detail.add_tracks_cta')}
      </Button>
      <Button
        leftSection={<IconBrandSpotify size={16} />}
        variant="default"
        onClick={() => setImportOpen(true)}
      >
        {t('playlists.detail.import_spotify_cta')}
      </Button>
      <TextInput
        placeholder={t('playlists.detail.tracks_search_placeholder')}
        leftSection={<IconSearch size={16} />}
        value={search}
        onChange={(e) => setSearch(e.currentTarget.value)}
        // shrinks before it wraps onto a row of its own
        style={{ flex: 1, minWidth: 180, maxWidth: 280 }}
      />
    </Group>
  );

  const tilesList = (
    <Stack gap="md" className={classes.column}>
      {controls}
      <div className={classes.tracks}>
        {tracks.length === 0 ? (
          <EmptyState
            title={t('playlists.detail.empty_tracks_title')}
            body={t('playlists.detail.empty_tracks_body')}
          />
        ) : (
          <PlaylistTracksList
            tracks={filtered}
            // the list index is absolute only while no filter hides rows
            onMove={search.trim() === '' ? move : () => {}}
            onRemove={handleRemoveTrack}
            reorderDisabled={search.trim() !== ''}
            onPlayTrack={onPlay}
            currentTrackId={playback.track.current?.id ?? null}
            playing={playback.queue.status === 'playing'}
            onTogglePlay={playback.controls.togglePlayPause}
            playlistId={id}
          />
        )}
        {tracksQ.hasMore ? (
          <Button
            variant="default"
            mt="md"
            fullWidth
            loading={tracksQ.isLoadingMore}
            onClick={tracksQ.loadMore}
          >
            {t('playlists.detail.load_more', {
              count: (tracksQ.data?.total ?? 0) - tracks.length,
            })}
          </Button>
        ) : null}
      </div>
    </Stack>
  );

  return (
    <Stack gap="md" className={isDesktop ? classes.page : undefined}>
      <PageCrumbs>
        <Breadcrumbs>
          <Anchor component={Link} to="/playlists">
            {t('playlists.page_title')}
          </Anchor>
          <span>{playlist.name}</span>
        </Breadcrumbs>
      </PageCrumbs>

      <PlaylistMetaPanel
        playlist={playlist}
        onPatch={handlePatch}
        titleSlot={
          <>
            {playlist.is_master ? <MasterBadge /> : null}
            {playlist.needs_republish ? <DriftBadge /> : null}
            {playlist.ytmusic_needs_republish ? <DriftBadge target="ytmusic" /> : null}
          </>
        }
        publishSlot={
          <Group gap="sm" align="center">
            <PublishButton playlist={playlist} trackIds={tracks.map((t) => t.track_id)} />
            <PublishYtMusicButton playlist={playlist} trackIds={tracks.map((t) => t.track_id)} />
            <MergeIntoMasterButton playlist={playlist} />
            {publicPage && !playlist.is_master ? (
              <EpisodeButton playlistId={playlist.id} page={publicPage} />
            ) : null}
            <CopyPlaylistButton playlistId={playlist.id} trackCount={tracks.length} />
            {playlist.spotify_playlist_id ? (
              <Tooltip label={t('playlists.detail.open_spotify')} withinPortal>
                <ActionIcon
                  component="a"
                  href={`https://open.spotify.com/playlist/${playlist.spotify_playlist_id}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  variant="subtle"
                  color="gray"
                  size="lg"
                  aria-label={t('playlists.detail.open_spotify')}
                >
                  <IconBrandSpotify size={22} />
                </ActionIcon>
              </Tooltip>
            ) : null}
            {playlist.ytmusic_playlist_id ? (
              <Tooltip label={t('playlists.detail.open_ytmusic')} withinPortal>
                <ActionIcon
                  component="a"
                  href={`https://music.youtube.com/playlist?list=${playlist.ytmusic_playlist_id}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  variant="subtle"
                  color="gray"
                  size="lg"
                  aria-label={t('playlists.detail.open_ytmusic')}
                >
                  <IconBrandYoutube size={22} />
                </ActionIcon>
              </Tooltip>
            ) : null}
            {/* rare and destructive: off the title row */}
            <Menu position="bottom-end">
              <Menu.Target>
                <ActionIcon variant="subtle" color="gray" size="lg" aria-label={t('playlists.detail.actions_aria')}>
                  <IconDotsVertical size={18} />
                </ActionIcon>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Item color="red" onClick={openDelete}>
                  {t('playlists.detail.delete_cta')}
                </Menu.Item>
              </Menu.Dropdown>
            </Menu>
          </Group>
        }
      />

      {isDesktop ? (
        <Flex gap="lg" align="flex-start" wrap="nowrap" className={classes.split}>
          <PlaylistPlayerPanel playlistId={id} items={tracks} />
          {tilesList}
        </Flex>
      ) : (
        tilesList
      )}

      <AddTracksModal
        opened={addOpen}
        onClose={() => setAddOpen(false)}
        playlistId={id}
        isMaster={playlist.is_master}
        onAdded={() => {
          /* invalidations happen inside the hook */
        }}
      />
      <ImportSpotifyModal
        opened={importOpen}
        onClose={() => setImportOpen(false)}
        playlistId={id}
      />
    </Stack>
  );
}
