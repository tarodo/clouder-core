import { useMemo, useState } from 'react';
import { Stack } from '@mantine/core';
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from '@dnd-kit/core';
import {
  SortableContext,
  sortableKeyboardCoordinates,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import type { PlaylistTrack } from '../lib/playlistTypes';
import { PlaylistTrackRow, PlaylistTrackRowView } from './PlaylistTrackRow';

export interface PlaylistTracksListProps {
  tracks: PlaylistTrack[];
  /** Dragged track and its new index in `tracks`. */
  onMove: (trackId: string, newIndex: number) => void;
  onRemove: (track: PlaylistTrack) => void;
  reorderDisabled?: boolean;
  /** Called when the user clicks play on a track row. */
  onPlayTrack?: (track: PlaylistTrack) => void;
  /** track_id of the currently playing track for highlight. */
  currentTrackId?: string | null;
  /** True when the current track is actively playing. */
  playing?: boolean;
  /** Toggle play/pause of the current track. */
  onTogglePlay?: () => void;
  /** Playlist id — forwarded to each row so the YT Music badge can call the API. */
  playlistId: string;
}

export function PlaylistTracksList({
  tracks,
  onMove,
  onRemove,
  reorderDisabled = false,
  onPlayTrack,
  currentTrackId,
  playing,
  onTogglePlay,
  playlistId,
}: PlaylistTracksListProps) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const ids = useMemo(() => tracks.map((t) => t.track_id), [tracks]);
  const [activeId, setActiveId] = useState<string | null>(null);

  function onDragStart(event: DragStartEvent) {
    if (reorderDisabled) return;
    setActiveId(String(event.active.id));
  }

  function onDragEnd(event: DragEndEvent) {
    setActiveId(null);
    if (reorderDisabled) return;
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const oldIndex = ids.indexOf(String(active.id));
    const newIndex = ids.indexOf(String(over.id));
    if (oldIndex === -1 || newIndex === -1) return;
    onMove(String(active.id), newIndex);
  }

  const activeIndex = activeId ? ids.indexOf(activeId) : -1;
  const activeTrack = activeIndex >= 0 ? tracks[activeIndex] : null;

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
      onDragCancel={() => setActiveId(null)}
    >
      <SortableContext items={ids} strategy={verticalListSortingStrategy}>
        <Stack gap="xs">
          {tracks.map((t, i) => (
            <PlaylistTrackRow
              key={t.track_id}
              track={t}
              position={i + 1}
              onRemove={onRemove}
              reorderDisabled={reorderDisabled}
              onPlay={onPlayTrack ? () => onPlayTrack(t) : undefined}
              isCurrent={t.track_id === currentTrackId}
              isPlaying={!!playing && t.track_id === currentTrackId}
              onToggle={onTogglePlay}
              playlistId={playlistId}
            />
          ))}
        </Stack>
      </SortableContext>
      {/* The dragged tile lives in its own layer: immune to list re-renders
          (e.g. playback ticks). dropAnimation={null} makes the overlay vanish
          on release — no "spring back to the source slot" animation, since the
          list has already reordered to the drop position underneath. */}
      <DragOverlay dropAnimation={null}>
        {activeTrack ? (
          <PlaylistTrackRowView
            track={activeTrack}
            position={activeIndex + 1}
            onRemove={() => {}}
            onPlay={onPlayTrack ? () => {} : undefined}
            isCurrent={activeTrack.track_id === currentTrackId}
            playlistId={playlistId}
            overlay
          />
        ) : null}
      </DragOverlay>
    </DndContext>
  );
}
