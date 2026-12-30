import { useEffect } from 'react';
import {
  Avatar,
  Button,
  Card,
  ColorInput,
  FileButton,
  Group,
  Select,
  SimpleGrid,
  Stack,
  Text,
  Textarea,
  TextInput,
  Title,
} from '@mantine/core';
import { useForm } from '@mantine/form';
import { notifications } from '@mantine/notifications';
import { useTranslation } from 'react-i18next';
import { toAvatar } from '../lib/avatar';
import { serverMessage } from '../lib/errors';
import type { PublicPageSettings, ThemeSlot } from '../lib/types';

const SOCIALS = [
  ['youtube', 'YouTube', 'https://www.youtube.com/@name'],
  ['instagram', 'Instagram', 'https://www.instagram.com/name'],
  ['tiktok', 'TikTok', 'https://www.tiktok.com/@name'],
  ['telegram', 'Telegram', 'https://t.me/name'],
] as const;

const EMPTY_SLOT: ThemeSlot = {
  playlist_id: '',
  name: '',
  color: '#ff4527',
  description: { ru: '', en: '' },
};

interface FormValues {
  avatar: string | null;
  tagline: { ru: string; en: string };
  socials: Record<string, string>;
  themes: ThemeSlot[];
}

function formFrom(s: PublicPageSettings): FormValues {
  return {
    avatar: s.avatar ?? null,
    tagline: s.tagline,
    socials: Object.fromEntries(SOCIALS.map(([key]) => [key, s.socials[key] ?? ''])),
    themes: [0, 1, 2].map((i) => s.themes[i] ?? EMPTY_SLOT),
  };
}

export interface SettingsFormProps {
  settings: PublicPageSettings;
  masters: { id: string; name: string }[];
  /** False before the first save: the form holds suggestions, so Save is on. */
  saved: boolean;
  onSave: (settings: PublicPageSettings) => Promise<unknown>;
  onDirty: (dirty: boolean) => void;
}

export function SettingsForm({ settings, masters, saved, onSave, onDirty }: SettingsFormProps) {
  const { t } = useTranslation();
  const p = (key: string, opts?: Record<string, unknown>) =>
    t(`public_page.settings.${key}`, opts);
  const required = (v: string) => (v.trim() ? null : p('required'));
  const inSlot = (check: (v: string) => string | null) => (v: string, values: FormValues, path: string) =>
    values.themes[Number(path.split('.')[1])]?.playlist_id ? check(v) : null;
  const form = useForm<FormValues>({
    initialValues: formFrom(settings),
    validate: {
      tagline: { ru: required, en: required },
      themes: {
        name: inSlot((v) =>
          !v.trim() ? p('required') : v.trim().split(/\s+/).length > 2 ? p('two_words') : null,
        ),
        color: inSlot((v) => (/^#[0-9a-f]{6}$/i.test(v) ? null : p('color_invalid'))),
        description: { ru: inSlot(required), en: inSlot(required) },
      },
    },
  });

  const dirty = form.isDirty();
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  async function pickAvatar(file: File | null) {
    if (!file) return;
    try {
      form.setFieldValue('avatar', await toAvatar(file));
    } catch {
      notifications.show({ color: 'red', message: p('avatar_failed') });
    }
  }

  async function submit(values: FormValues) {
    try {
      await onSave({
        avatar: values.avatar,
        tagline: values.tagline,
        socials: values.socials,
        themes: values.themes.map((slot) => (slot.playlist_id ? slot : null)),
      });
      form.resetDirty(values);
      notifications.show({ color: 'green', message: p('saved') });
    } catch (err) {
      notifications.show({
        color: 'red',
        message: serverMessage(err) ?? t('public_page.errors.generic'),
      });
    }
  }

  return (
    <form onSubmit={form.onSubmit(submit)} noValidate>
      <Stack gap="lg">
        <Group gap="md">
          <Avatar
            size={64}
            radius="xl"
            alt={p('avatar')}
            src={form.values.avatar ? `data:image/jpeg;base64,${form.values.avatar}` : null}
          />
          <Stack gap={4}>
            <Group gap="xs">
              <FileButton
                onChange={(file) => void pickAvatar(file)}
                accept="image/png,image/jpeg,image/webp"
                inputProps={{ 'aria-label': p('avatar_pick') }}
              >
                {(props) => (
                  <Button size="xs" variant="default" {...props}>
                    {p('avatar_pick')}
                  </Button>
                )}
              </FileButton>
              {form.values.avatar ? (
                <Button
                  size="xs"
                  variant="subtle"
                  color="gray"
                  onClick={() => form.setFieldValue('avatar', null)}
                >
                  {p('avatar_reset')}
                </Button>
              ) : null}
            </Group>
            <Text size="xs" c="dimmed">
              {form.values.avatar ? p('avatar_own') : p('avatar_default')}
            </Text>
          </Stack>
        </Group>

        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput label={p('tagline_ru')} maxLength={200} {...form.getInputProps('tagline.ru')} />
          <TextInput label={p('tagline_en')} maxLength={200} {...form.getInputProps('tagline.en')} />
        </SimpleGrid>

        <Stack gap="xs">
          <Title order={4}>{p('socials')}</Title>
          <Text size="sm" c="dimmed">
            {p('socials_hint')}
          </Text>
          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            {SOCIALS.map(([key, label, placeholder]) => (
              <TextInput
                key={key}
                type="url"
                label={label}
                placeholder={placeholder}
                {...form.getInputProps(`socials.${key}`)}
              />
            ))}
          </SimpleGrid>
        </Stack>

        <Stack gap="xs">
          <Title order={4}>{p('themes')}</Title>
          <Text size="sm" c="dimmed">
            {p('themes_hint')}
          </Text>
          <SimpleGrid cols={{ base: 1, md: 3 }}>
            {form.values.themes.map((slot, i) => (
              <Card key={i} withBorder component="fieldset" padding="sm">
                <Stack gap="xs">
                  <Select
                    label={p('slot', { number: i + 1 })}
                    placeholder={p('slot_empty')}
                    data={masters.map((m) => ({ value: m.id, label: m.name }))}
                    clearable
                    value={slot.playlist_id || null}
                    onChange={(v) => form.setFieldValue(`themes.${i}.playlist_id`, v ?? '')}
                  />
                  {slot.playlist_id ? (
                    <>
                      <TextInput
                        label={p('name')}
                        maxLength={20}
                        {...form.getInputProps(`themes.${i}.name`)}
                      />
                      <ColorInput
                        label={p('color')}
                        format="hex"
                        {...form.getInputProps(`themes.${i}.color`)}
                      />
                      <Textarea
                        label={p('description_ru')}
                        autosize
                        minRows={3}
                        maxLength={200}
                        {...form.getInputProps(`themes.${i}.description.ru`)}
                      />
                      <Textarea
                        label={p('description_en')}
                        autosize
                        minRows={3}
                        maxLength={200}
                        {...form.getInputProps(`themes.${i}.description.en`)}
                      />
                    </>
                  ) : null}
                </Stack>
              </Card>
            ))}
          </SimpleGrid>
        </Stack>

        <Group>
          <Button type="submit" loading={form.submitting} disabled={saved && !form.isDirty()}>
            {t('public_page.save')}
          </Button>
        </Group>
      </Stack>
    </form>
  );
}
