import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { testTheme } from '../../../../test/theme';
import { PlaylistFormDialog, type PlaylistFormMode } from '../PlaylistFormDialog';

function renderDialog(
  mode: PlaylistFormMode,
  initial: { name: string; description: string | null; is_master?: boolean } = {
    name: 'Week 51',
    description: null,
  },
) {
  const onSubmit = vi.fn();
  render(
    <MantineProvider theme={testTheme}>
      <PlaylistFormDialog
        mode={mode}
        opened
        initial={initial}
        submitting={false}
        onClose={() => {}}
        onSubmit={onSubmit}
      />
    </MantineProvider>,
  );
  return { onSubmit, dialog: screen.getByRole('dialog') };
}

describe('PlaylistFormDialog master switch', () => {
  it('submits is_master: true on create', async () => {
    const user = userEvent.setup();
    const { onSubmit, dialog } = renderDialog('create', { name: '', description: null });
    await user.type(within(dialog).getByLabelText('Name'), 'Deep master');
    await user.click(within(dialog).getByRole('switch', { name: /^Master playlist/ }));
    await user.click(within(dialog).getByRole('button', { name: 'Create' }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'Deep master', is_master: true }),
    );
  });

  it('submits is_master: true on edit', async () => {
    const user = userEvent.setup();
    const { onSubmit, dialog } = renderDialog('rename');
    const sw = within(dialog).getByRole('switch', { name: /^Master playlist/ });
    expect(sw).not.toBeChecked();
    await user.click(sw);
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ is_master: true }));
  });

  it('starts from the current master flag when editing', () => {
    const { dialog } = renderDialog('rename', {
      name: 'Deep master',
      description: null,
      is_master: true,
    });
    expect(within(dialog).getByRole('switch', { name: /^Master playlist/ })).toBeChecked();
  });

  it('has no master switch in the description editor', () => {
    const { dialog } = renderDialog('edit-description');
    expect(within(dialog).queryByRole('switch', { name: /^Master playlist/ })).toBeNull();
  });
});
