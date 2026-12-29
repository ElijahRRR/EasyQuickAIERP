import http from '@/utils/http'

export interface Team {
  id: number
  name: string
}
export interface Me {
  name: string
  /** 能看全部团队 */
  superuser: boolean
  teamId: number | null
  role: 'admin' | 'member' | null
  /** 能看到的团队 */
  teams: Team[]
}

export const signIn = (email: string, password: string) =>
  http.post('/api/sign-in', { data: { email, password }, quiet: true })
export const signOut = () => http.post('/api/sign-out')
export const getMe = () => http.get<Me>('/api/me')
