import { useEffect, useMemo, useState } from 'react';
import {
  Button,
  Checkbox,
  Group,
  Modal,
  ScrollArea,
  Select,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useStyles } from '../../../hooks/useStyles';
import { useCategoriesByStyle } from '../../categories/hooks/useCategoriesByStyle';
import { useCategoryTracks } from '../../categories/hooks/useCategoryTracks';
import { useAddTracksToPlaylist } from '../hooks/useAddTracksToPlaylist';
import { notifications } from '@mantine/notifications';
import { ApiError } from '../../../api/error';
import type { TrackPlacement } from '../lib/playlistTypes';
import { PlacementControl } from './PlacementControl';
import { useTelemetry } from '../../../lib/telemetry/hooks';

export interface AddTracksModalProps {
  opened: boolean;
  onClose: () => void;
  playlistId: string;
  isMaster?: boolean;
  onAdded: () => void;
}

export function AddTracksModal({
  opened,
  onClose,
  playlistId,
  isMaster = false,
  onAdded,
}: AddTracksModalProps) {
  const { t } = useTranslation();
  const stylesQ = useStyles();
  const [styleId, setStyleId] = useState<string | null>(null);
  const [categoryId, setCategoryId] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [placement, setPlacement] = useState<TrackPlacement>('bottom');

  const categoriesQ = useCategoriesByStyle(styleId ?? '');
  const tracksQ = useCategoryTracks(categoryId ?? '', '', 'added_at', 'desc', [], 'all');
  const addMut = useAddTracksToPlaylist();
  const telemetry = useTelemetry();

  useEffect(() => {
    if (!opened) {
      setStyleId(null);
      setCategoryId(null);
      setSearch('');
      setSelected(new Set());
      setPlacement('bottom');
    }
  }, [opened]);

  const trackItems = (tracksQ.data?.pages ?? []).flatMap((p) => p.items);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return trackItems;
    return trackItems.filter((tr) => tr.title.toLowerCase().includes(q));
  }, [trackItems, search]);

  function toggle(id: string) {
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  }

  async function handleSubmit() {
    if (selected.size === 0) return;
    try {
      const res = await addMut.mutateAsync({
        playlistId,
        trackIds: Array.from(selected),
        placement: isMaster ? placement : undefined,
      });
      telemetry.track('playlist_add', {
        track_ids: Array.from(selected),
        playlist_id: playlistId,
        track_count: selected.size,
        source_category_id: categoryId ?? null,
      });
      notifications.show({
        message: t('playlists.toast.tracks_added', { count: res.added.length }),
        color: 'green',
      });
      onAdded();
      onClose();
    } catch (err) {
      if (
        err instanceof ApiError &&
        err.status === 403 &&
        err.code === 'track_not_in_user_scope'
      ) {
        const raw = err.raw as { missing_track_ids?: string[] } | undefined;
        const count = raw?.missing_track_ids?.length ?? 0;
        notifications.show({
          message: t('playlists.errors.tracks_not_accessible_count', { count }),
          color: 'red',
        });
      } else {
        notifications.show({ message: t('playlists.toast.generic_error'), color: 'red' });
      }
    }
  }

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      size="lg"
      title={t('playlists.add_tracks.title')}
      transitionProps={{ duration: 0 }}
    >
      <Stack gap="md">
        <Group gap="sm" grow>
          <Select
            label={t('playlists.add_tracks.style_label')}
            data={(stylesQ.data?.items ?? []).map((s) => ({ value: s.id, label: s.name }))}
            value={styleId}
            onChange={(v) => {
              setStyleId(v);
              setCategoryId(null);
            }}
          />
          <Select
            label={t('playlists.add_tracks.category_label')}
            data={(categoriesQ.data?.items ?? []).map((c) => ({ value: c.id, label: c.name }))}
            value={categoryId}
            onChange={setCategoryId}
            disabled={!styleId}
          />
        </Group>
        <TextInput
          placeholder={t('playlists.add_tracks.search_placeholder')}
          value={search}
          onChange={(e) => setSearch(e.currentTarget.value)}
          disabled={!categoryId}
        />
        <ScrollArea h={320}>
          <Stack gap={4}>
            {!categoryId ? null : filtered.length === 0 ? (
              <Text c="dimmed">{t('playlists.add_tracks.empty_category')}</Text>
            ) : (
              filtered.map((tr) => (
                <Checkbox
                  key={tr.id}
                  label={tr.title}
                  checked={selected.has(tr.id)}
                  onChange={() => toggle(tr.id)}
                />
              ))
            )}
          </Stack>
        </ScrollArea>
        {isMaster && <PlacementControl value={placement} onChange={setPlacement} />}
        <Group justify="space-between">
          <Text c="dimmed" size="sm">
            {t('playlists.add_tracks.selected_count', { count: selected.size })}
          </Text>
          <Group gap="sm">
            <Button variant="default" onClick={onClose} disabled={addMut.isPending}>
              {t('playlists.form.cancel')}
            </Button>
            <Button
              onClick={() => void handleSubmit()}
              loading={addMut.isPending}
              disabled={selected.size === 0}
            >
              {t('playlists.add_tracks.submit', { count: selected.size })}
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}
