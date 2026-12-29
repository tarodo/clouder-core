import { Button, Group, Menu, Stack, Text } from '@mantine/core';
import { modals } from '@mantine/modals';
import { notifications } from '@mantine/notifications';
import { IconChevronDown } from '@tabler/icons-react';
import { useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { useTranslation } from 'react-i18next';
import { ApiError } from '../../../api/error';
import { usePlaylists } from '../hooks/usePlaylists';
import { useMergeIntoMaster } from '../hooks/useMergeIntoMaster';
import type { Playlist, TrackPlacement } from '../lib/playlistTypes';
import { PlacementControl } from './PlacementControl';

const SERVER_MESSAGE_CODES = new Set(['invalid_state', 'playlist_track_limit']);

export function MergeIntoMasterButton({ playlist }: { playlist: Playlist }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const qc = useQueryClient();
  // all statuses: a master stays a merge target even when marked completed
  const listQ = usePlaylists({ limit: 200, enabled: !playlist.is_master });
  const merge = useMergeIntoMaster(playlist.id);
  const masters = (listQ.data?.items ?? []).filter((p) => p.is_master);

  if (playlist.is_master || masters.length === 0) return null;

  async function runMerge(master: Playlist, placement: TrackPlacement) {
    try {
      const res = await merge.mutateAsync({ masterId: master.id, placement });
      const id = notifications.show({
        color: 'green',
        message: (
          <Group gap="sm" justify="space-between" wrap="nowrap">
            <Text size="sm">
              {t('playlists.masters.merged', {
                added: res.added,
                skipped: res.skipped_duplicates,
              })}
            </Text>
            <Button
              size="compact-sm"
              variant="subtle"
              onClick={() => {
                notifications.hide(id);
                navigate(`/playlists/${master.id}`);
              }}
            >
              {t('playlists.masters.open_master')}
            </Button>
          </Group>
        ),
      });
    } catch (err) {
      // the master may be gone (deleted elsewhere): refresh the menu
      void qc.invalidateQueries({ queryKey: ['playlists', 'list'] });
      notifications.show({
        color: 'red',
        message:
          err instanceof ApiError && SERVER_MESSAGE_CODES.has(err.code)
            ? err.message
            : t('playlists.toast.generic_error'),
      });
    }
  }

  function confirm(master: Playlist) {
    let placement: TrackPlacement = 'top';
    modals.openConfirmModal({
      title: t('playlists.masters.merge_confirm_title'),
      children: (
        <Stack gap="md">
          <Text size="sm">
            {t('playlists.masters.merge_confirm_body', {
              count: playlist.track_count,
              name: master.name,
            })}
          </Text>
          <PlacementControl
            defaultValue={placement}
            onChange={(v) => {
              placement = v;
            }}
          />
        </Stack>
      ),
      labels: { confirm: t('playlists.masters.merge_confirm'), cancel: t('playlists.form.cancel') },
      onConfirm: () => void runMerge(master, placement),
    });
  }

  return (
    <Menu position="bottom-end">
      <Menu.Target>
        <Button
          variant="default"
          loading={merge.isPending}
          rightSection={<IconChevronDown size={16} />}
        >
          {t('playlists.masters.merge_cta')}
        </Button>
      </Menu.Target>
      <Menu.Dropdown>
        {masters.map((m) => (
          <Menu.Item key={m.id} onClick={() => confirm(m)}>
            {m.name}
          </Menu.Item>
        ))}
      </Menu.Dropdown>
    </Menu>
  );
}
