import { createBrowserRouter } from 'react-router';
import { Navigate } from 'react-router';
import { AppShellLayout } from './_layout';
import { LoginPage } from './login';
import { AuthReturnPage } from './auth.return';
import { HomePage } from '../features/home/routes/HomePage';
import { CategoriesIndexRedirect } from '../features/categories/routes/CategoriesIndexRedirect';
import { CategoriesListPage } from '../features/categories/routes/CategoriesListPage';
import { CategoryDetailPage } from '../features/categories/routes/CategoryDetailPage';
import { TriageIndexRedirect } from '../features/triage/routes/TriageIndexRedirect';
import { TriageListPage } from '../features/triage/routes/TriageListPage';
import { TriageDetailPage } from '../features/triage/routes/TriageDetailPage';
import { BucketDetailPage } from '../features/triage/routes/BucketDetailPage';
import { BucketPlayerPage } from '../features/triage/routes/BucketPlayerPage';
import {
  CurateIndexRedirect,
  CurateStyleResume,
  CurateSessionPage,
  CurateBlockStart,
} from '../features/curate';
import { PlaylistsListPage } from '../features/playlists/routes/PlaylistsListPage';
import { PlaylistDetailPage } from '../features/playlists/routes/PlaylistDetailPage';
import { PlaylistPlayerPage } from '../features/playlists/routes/PlaylistPlayerPage';
import { ProfilePage } from './profile';
import { SimilarTracksPage } from '../features/similar/SimilarTracksPage';
import { NotFoundPage } from './not-found';
import { RouteErrorBoundary } from '../components/RouteErrorBoundary';
import { requireAuth, redirectIfAuthenticated } from '../auth/requireAuth';
import { requireAdmin } from '../auth/requireAdmin';
import { AdminLayout } from '../features/admin/routes/AdminLayout';
import { AdminCoveragePage } from '../features/admin/routes/AdminCoveragePage';
import { AdminSpotifyNotFoundPage } from '../features/admin/routes/AdminSpotifyNotFoundPage';
import { AdminYoutubeReviewPage } from '../features/admin/routes/AdminYoutubeReviewPage';
import { AdminEnrichmentBacklogPage } from '../features/admin/routes/AdminEnrichmentBacklogPage';
import { AdminEnrichmentRunsPage } from '../features/admin/routes/AdminEnrichmentRunsPage';
import { AdminEnrichmentRunDetailPage } from '../features/admin/routes/AdminEnrichmentRunDetailPage';
import { AdminAutoEnrichPage } from '../features/admin/routes/AdminAutoEnrichPage';
import { AdminPublicPage } from '../features/publicPage/routes/AdminPublicPage';
import { AdminAnalyticsPage } from '../features/admin/routes/AdminAnalyticsPage';
import { AdminArtistEnrichmentBacklogPage } from '../features/admin/routes/AdminArtistEnrichmentBacklogPage';
import { AdminArtistEnrichmentRunsPage } from '../features/admin/routes/AdminArtistEnrichmentRunsPage';
import { AdminArtistEnrichmentRunDetailPage } from '../features/admin/routes/AdminArtistEnrichmentRunDetailPage';
import { LibraryIndexRedirect, LibraryListPage, ArtistsListPage, LabelDetailPage, ArtistDetailPage } from '../features/library';

export const router = createBrowserRouter([
  {
    path: '/login',
    element: <LoginPage />,
    loader: redirectIfAuthenticated,
    errorElement: <RouteErrorBoundary />,
  },
  {
    path: '/auth/return',
    element: <AuthReturnPage />,
    errorElement: <RouteErrorBoundary />,
  },
  {
    // SDK account_error lands here (PlaybackProvider). No redirectIfAuthenticated:
    // the user is signed in, only their Spotify plan lacks Premium.
    path: '/auth/premium-required',
    element: <LoginPage error="premium_required" />,
    errorElement: <RouteErrorBoundary />,
  },
  {
    element: <AppShellLayout />,
    loader: requireAuth,
    errorElement: <RouteErrorBoundary />,
    children: [
      { index: true, element: <HomePage /> },
      {
        path: 'categories',
        children: [
          { index: true, element: <CategoriesIndexRedirect /> },
          { path: ':styleId', element: <CategoriesListPage /> },
          { path: ':styleId/:id', element: <CategoryDetailPage /> },
          // the phone player was a page of its own: an old link opens the category
          { path: ':styleId/:id/player', element: <Navigate to=".." relative="path" replace /> },
        ],
      },
      {
        path: 'triage',
        children: [
          { index: true, element: <TriageIndexRedirect /> },
          { path: ':styleId', element: <TriageListPage /> },
          { path: ':styleId/:id', element: <TriageDetailPage /> },
          {
            path: ':styleId/:id/buckets/:bucketId',
            element: <BucketDetailPage />,
            children: [{ path: 'player', element: <BucketPlayerPage /> }],
          },
        ],
      },
      {
        path: 'curate',
        children: [
          { index: true, element: <CurateIndexRedirect /> },
          { path: ':styleId', element: <CurateStyleResume /> },
          { path: ':styleId/:blockId', element: <CurateBlockStart /> },
          { path: ':styleId/:blockId/:bucketId', element: <CurateSessionPage /> },
        ],
      },
      {
        path: 'library',
        children: [
          { index: true, element: <LibraryIndexRedirect /> },
          { path: ':styleId', element: <LibraryListPage /> },
          { path: ':styleId/artists', element: <ArtistsListPage /> },
        ],
      },
      { path: 'artists/:artistId', element: <ArtistDetailPage /> },
      { path: 'labels/:labelId', element: <LabelDetailPage /> },
      { path: 'similar/:trackId', element: <SimilarTracksPage /> },
      {
        path: 'playlists',
        children: [
          { index: true, element: <PlaylistsListPage /> },
          {
            path: ':id',
            element: <PlaylistDetailPage />,
            children: [{ path: 'player', element: <PlaylistPlayerPage /> }],
          },
        ],
      },
      { path: 'profile', element: <ProfilePage /> },
      {
        path: 'admin',
        element: <AdminLayout />,
        loader: requireAdmin,
        children: [
          { index: true, element: <Navigate to="/admin/coverage" replace /> },
          { path: 'coverage', element: <AdminCoveragePage /> },
          { path: 'spotify-not-found', element: <AdminSpotifyNotFoundPage /> },
          { path: 'youtube-review', element: <AdminYoutubeReviewPage /> },
          { path: 'labels/enrich', element: <AdminEnrichmentBacklogPage /> },
          { path: 'labels/enrich/runs', element: <AdminEnrichmentRunsPage /> },
          { path: 'labels/enrich/runs/:runId', element: <AdminEnrichmentRunDetailPage /> },
          { path: 'artists/enrich', element: <AdminArtistEnrichmentBacklogPage /> },
          { path: 'artists/enrich/runs', element: <AdminArtistEnrichmentRunsPage /> },
          { path: 'artists/enrich/runs/:runId', element: <AdminArtistEnrichmentRunDetailPage /> },
          { path: 'auto-enrich', element: <AdminAutoEnrichPage /> },
          { path: 'analytics', element: <AdminAnalyticsPage /> },
          { path: 'public-page', element: <AdminPublicPage /> },
        ],
      },
    ],
  },
  { path: '*', element: <NotFoundPage /> },
], { basename: import.meta.env.BASE_URL });
