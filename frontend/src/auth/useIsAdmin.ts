import { useContext } from 'react';
import { AuthContext } from './AuthProvider';

export function useIsAdmin(): boolean {
  const state = useContext(AuthContext)?.state;
  return state?.status === 'authenticated' && state.user.is_admin;
}
