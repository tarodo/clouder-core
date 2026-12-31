import { useState } from 'react';
import { Accordion, Badge, Button, Group, Stack, Switch, Text, Textarea } from '@mantine/core';
import { notifications } from '@mantine/notifications';
import { useTranslation } from 'react-i18next';
import { usePageLines, useSavePageLine } from '../hooks/usePublicPage';
import { serverMessage } from '../lib/errors';
import type { PageLineBody, PublicPageLine } from '../lib/types';

const MAX_LENGTH = 200;

function LineRow({ line }: { line: PublicPageLine }) {
  const { t } = useTranslation();
  const p = (key: string) => t(`public_page.lines.${key}`);
  const save = useSavePageLine();
  const saved = line.ru ?? '';
  // null: nothing typed, so the field follows the saved text.
  const [typed, setTyped] = useState<string | null>(null);
  const text = typed ?? saved;

  function send(body: PageLineBody, done?: () => void) {
    save.mutate(
      { kind: line.kind, id: line.id, ...body },
      {
        onSuccess: done,
        onError: (err) =>
          notifications.show({
            color: 'red',
            message: serverMessage(err) ?? t('public_page.errors.generic'),
          }),
      },
    );
  }

  return (
    <Stack gap={4} role="group" aria-label={line.name}>
      <Group gap="xs">
        <Text fw={500}>{line.name}</Text>
        <Text size="xs" c="dimmed">
          {p(line.kind)}
        </Text>
        {line.edited ? (
          <Badge size="sm" variant="light" color="gray">
            {p('edited')}
          </Badge>
        ) : null}
      </Group>
      <Text size="sm" c="dimmed">
        {line.en}
      </Text>
      <Group gap="sm" align="center">
        <Textarea
          autosize
          minRows={1}
          flex="1 1 260px"
          aria-label={p('ru')}
          placeholder={p('untranslated')}
          maxLength={MAX_LENGTH}
          value={text}
          onChange={(e) => setTyped(e.currentTarget.value.replace(/\s*\n\s*/g, ' '))}
        />
        <Button
          size="xs"
          variant="default"
          loading={save.isPending}
          disabled={text.trim() === saved}
          onClick={() => send({ ru: text.trim() || null, hidden: line.hidden }, () => setTyped(null))}
        >
          {t('public_page.save')}
        </Button>
        <Switch
          label={p('shown')}
          checked={!line.hidden}
          disabled={save.isPending}
          onChange={(e) => send({ hidden: !e.currentTarget.checked })}
        />
      </Group>
    </Stack>
  );
}

/** Descriptions of the episodes' artists and labels, as the player shows them. */
export function LinesEditor() {
  const { t } = useTranslation();
  const { data: lines, refetch } = usePageLines();
  if (!lines?.length) return null;
  return (
    // Translations arrive in the background: ask again when the list is opened.
    <Accordion variant="contained" onChange={(open) => open && void refetch()}>
      <Accordion.Item value="lines">
        <Accordion.Control>
          {t('public_page.lines.title')}{' '}
          <Text span c="dimmed">
            {lines.length}
          </Text>
        </Accordion.Control>
        <Accordion.Panel>
          <Stack gap="lg">
            <Text size="sm" c="dimmed">
              {t('public_page.lines.hint')}
            </Text>
            {lines.map((line) => (
              <LineRow key={`${line.kind} ${line.id}`} line={line} />
            ))}
          </Stack>
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
