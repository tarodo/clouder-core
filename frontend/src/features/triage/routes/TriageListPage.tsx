import { Button, Group, Stack, Title } from '@mantine/core';
import { useDisclosure } from '@mantine/hooks';
import { Navigate, useNavigate, useParams, useSearchParams } from 'react-router';
import { useTranslation } from 'react-i18next';
import { useEffect } from 'react';
import { StyleSelector } from '../../../components/StyleSelector';
import { useStyles } from '../../../hooks/useStyles';
import { IconPlus } from '../../../components/icons';
import { TriageBlocksList } from '../components/TriageBlocksList';
import { CreateTriageBlockDialog } from '../components/CreateTriageBlockDialog';
import { writeLastVisitedTriageStyle } from '../lib/lastVisitedTriageStyle';

export function TriageListPage() {
  const { styleId } = useParams<{ styleId: string }>();
  const navigate = useNavigate();
  const { t } = useTranslation();
  const { data: styles, isPending: stylesPending } = useStyles();
  const [opened, { open, close }] = useDisclosure(false);
  const [searchParams, setSearchParams] = useSearchParams();

  useEffect(() => {
    if (styleId) writeLastVisitedTriageStyle(styleId);
  }, [styleId]);

  useEffect(() => {
    if (searchParams.get('create') === '1') {
      open();
      const next = new URLSearchParams(searchParams);
      next.delete('create');
      setSearchParams(next, { replace: true });
    }
  }, [searchParams, open, setSearchParams]);

  if (!styleId) return <Navigate to="/triage" replace />;

  const style = styles?.items.find((s) => s.id === styleId);
  const styleName = style?.name ?? '';

  return (
    <Stack gap="lg">
      <Group justify="space-between" wrap="nowrap">
        <Title order={2}>{t('triage.page_title')}</Title>
        <Group gap="md">
          <StyleSelector
            value={styleId}
            onChange={(next) => navigate(`/triage/${next}`)}
          />
          <Button leftSection={<IconPlus size={16} />} onClick={open}>
            {t('triage.create_cta')}
          </Button>
        </Group>
      </Group>

      <TriageBlocksList styleId={styleId} />

      {/* Opens once styles load: the proposed week depends on `ingested_to`. */}
      <CreateTriageBlockDialog
        opened={opened && !stylesPending}
        onClose={close}
        styleId={styleId}
        styleName={styleName}
        ingestedTo={style?.ingested_to}
        onCreated={(b) => navigate(`/curate/${b.style_id}/${b.id}`)}
      />
    </Stack>
  );
}
