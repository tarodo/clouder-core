import { Alert, Anchor, Badge, Button, Group, List, Stack, Text } from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { IconExternalLink } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { usePreviewPage, usePublishPage } from '../hooks/usePublicPage';
import { problemsOf, serverMessage } from '../lib/errors';
import type { Issue, PublicPageState } from '../lib/types';

function Issues({ title, color, items }: { title: string; color: string; items: Issue[] }) {
  if (items.length === 0) return null;
  return (
    <Alert color={color} title={title}>
      <List size="sm" spacing={4}>
        {items.map((item) => (
          <List.Item key={`${item.code} ${item.message}`}>{item.message}</List.Item>
        ))}
      </List>
    </Alert>
  );
}

const unique = (items: Issue[]) => [...new Map(items.map((i) => [i.message, i])).values()];

/** Preview, "Update page", and what stops it. `unsaved` blocks both: they work on saved data. */
export function PublishControls({ page, unsaved }: { page: PublicPageState; unsaved: boolean }) {
  const { t } = useTranslation();
  const preview = usePreviewPage();
  const publish = usePublishPage();

  // The page's own list is current; a run adds what only the network can tell (dead links).
  const fromRun = publish.isError ? problemsOf(publish.error) : (preview.data?.problems ?? []);
  const problems = unique([...page.problems, ...fromRun.filter((p) => NETWORK_CODES.has(p.code))]);
  const warnings = unique([
    ...page.warnings,
    ...(publish.data?.warnings ?? preview.data?.warnings ?? []),
  ]);

  function fail(err: unknown) {
    if (problemsOf(err).length > 0) return; // listed below
    notifications.show({
      color: 'red',
      message: serverMessage(err) ?? t('public_page.errors.generic'),
    });
  }

  function openPreview() {
    publish.reset();
    // Opened now, inside the click: after a request browsers treat it as a pop-up.
    const tab = window.open('', '_blank');
    if (tab) tab.opener = null;
    preview.mutate(undefined, {
      onSuccess: ({ url }) => {
        if (tab) tab.location.href = url;
      },
      onError: (err) => {
        tab?.close();
        fail(err);
      },
    });
  }

  function update() {
    preview.reset();
    publish.mutate(undefined, {
      onSuccess: () => notifications.show({ color: 'green', message: t('public_page.updated') }),
      onError: fail,
    });
  }

  return (
    <Stack gap="sm">
      <Group gap="sm">
        <Button
          variant="default"
          onClick={openPreview}
          loading={preview.isPending}
          disabled={unsaved || publish.isPending}
        >
          {t('public_page.preview')}
        </Button>
        <Button
          onClick={update}
          loading={publish.isPending}
          disabled={unsaved || preview.isPending}
        >
          {t('public_page.update')}
        </Button>
        {unsaved ? (
          <Text size="sm" c="dimmed">
            {t('public_page.save_first')}
          </Text>
        ) : page.changed ? (
          <Badge color="yellow" variant="light">
            {t('public_page.changed')}
          </Badge>
        ) : null}
      </Group>
      {preview.data ? (
        <Anchor href={preview.data.url} target="_blank" rel="noopener noreferrer" size="sm">
          {t('public_page.open_preview')}
        </Anchor>
      ) : null}
      <Group gap="xs">
        <Text size="sm" c="dimmed">
          {page.last_published_at
            ? t('public_page.last_update', {
                when: new Date(page.last_published_at).toLocaleString([], {
                  dateStyle: 'medium',
                  timeStyle: 'short',
                }),
              })
            : t('public_page.never_published')}
        </Text>
        {page.url && page.last_published_at ? (
          <Anchor href={page.url} target="_blank" rel="noopener noreferrer" size="sm">
            {page.url.replace(/^https:\/\/|\/$/g, '')} <IconExternalLink size={12} aria-hidden />
          </Anchor>
        ) : null}
      </Group>
      <Issues title={t('public_page.problems')} color="red" items={problems} />
      <Issues title={t('public_page.warnings')} color="yellow" items={warnings} />
    </Stack>
  );
}

const NETWORK_CODES = new Set(['link_dead', 'no_cover']);
