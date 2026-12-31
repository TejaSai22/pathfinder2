import { useQuery, useMutation, useQueryClient, QueryClient } from '@tanstack/react-query'
import { 
  jobsApi, 
  applicationsApi, 
  usersApi, 
  skillsApi, 
  notesApi,
  careersApi,
  occupationsApi,
  interviewsApi,
  analyticsApi,
  JobSearchParams,
  Application
} from '@/lib/api'

/**
 * How often views that another user can change are re-fetched while they're
 * on screen (applications, interviews, notes, notifications). React Query
 * pauses this while the tab is hidden, and also re-fetches on window focus.
 */
export const LIVE_REFETCH_MS = 5000

/**
 * Write a status change straight into every cached application list, so the
 * change shows the moment it's clicked. Returns the previous cache entries so
 * the change can be rolled back if the request fails.
 */
async function applyStatusOptimistically(
  queryClient: QueryClient,
  applicationIds: number[],
  status: string
) {
  await queryClient.cancelQueries({ queryKey: ['applications'] })
  const previous = queryClient.getQueriesData<Application[]>({ queryKey: ['applications'] })
  const ids = new Set(applicationIds)
  queryClient.setQueriesData<Application[]>({ queryKey: ['applications'] }, (old) =>
    Array.isArray(old)
      ? old.map(app => (ids.has(app.id) ? { ...app, status: status as Application['status'] } : app))
      : old
  )
  return previous
}

function rollback(queryClient: QueryClient, previous?: [readonly unknown[], Application[] | undefined][]) {
  previous?.forEach(([key, data]) => queryClient.setQueryData(key, data))
}

export function useJobs(params?: JobSearchParams, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: ['jobs', params],
    queryFn: () => jobsApi.list(params),
    staleTime: 10000,
    enabled: options?.enabled ?? true,
  })
}

export function useMyJobs() {
  return useQuery({
    queryKey: ['jobs', 'my'],
    queryFn: jobsApi.getMyJobs,
    staleTime: 10000,
  })
}

export function useJob(jobId: number) {
  return useQuery({
    queryKey: ['jobs', jobId],
    queryFn: () => jobsApi.get(jobId),
    enabled: !!jobId,
  })
}

export function useSkillGap(jobId: number, userId?: number) {
  return useQuery({
    queryKey: ['skill-gap', jobId, userId],
    queryFn: () => jobsApi.getSkillGap(jobId, userId),
    enabled: !!jobId,
  })
}

export function useCreateJob() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: jobsApi.create,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

export function useUpdateJob() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ jobId, data }: { jobId: number; data: Parameters<typeof jobsApi.update>[1] }) =>
      jobsApi.update(jobId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

export function useDeleteJob() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: jobsApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

export function useMyApplications() {
  return useQuery({
    queryKey: ['applications', 'my'],
    queryFn: applicationsApi.getMyApplications,
    staleTime: 5000,
    refetchInterval: LIVE_REFETCH_MS,
  })
}

export function useJobApplications(jobId: number) {
  return useQuery({
    queryKey: ['applications', 'job', jobId],
    queryFn: () => applicationsApi.getJobApplications(jobId),
    enabled: !!jobId,
    staleTime: 5000,
    refetchInterval: LIVE_REFETCH_MS,
  })
}

export function useCreateApplication() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: applicationsApi.create,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['applications'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

export function useUpdateApplicationStatus() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ applicationId, status, feedbackNotes }: { applicationId: number; status: string; feedbackNotes?: string }) =>
      applicationsApi.updateStatusWithFeedback(applicationId, status, feedbackNotes),
    onMutate: async ({ applicationId, status }) => ({
      previous: await applyStatusOptimistically(queryClient, [applicationId], status),
    }),
    onError: (_err, _vars, context) => rollback(queryClient, context?.previous),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['applications'] })
      queryClient.invalidateQueries({ queryKey: ['notifications'] })
    },
  })
}

export function useStudentApplications(studentId: number) {
  return useQuery({
    queryKey: ['applications', 'student', studentId],
    queryFn: () => applicationsApi.getStudentApplications(studentId),
    enabled: !!studentId,
    refetchInterval: LIVE_REFETCH_MS,
  })
}

export function useBulkUpdateApplications() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: applicationsApi.bulkUpdate,
    onMutate: async (data: Parameters<typeof applicationsApi.bulkUpdate>[0]) => ({
      previous: await applyStatusOptimistically(queryClient, data.application_ids, data.status),
    }),
    onError: (_err, _vars, context) => rollback(queryClient, context?.previous),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['applications'] })
      queryClient.invalidateQueries({ queryKey: ['notifications'] })
    },
  })
}

export function useSkills(params?: Parameters<typeof skillsApi.list>[0]) {
  return useQuery({
    queryKey: ['skills', params],
    queryFn: () => skillsApi.list(params),
    staleTime: 60000,
  })
}

export function useSkillCategories() {
  return useQuery({
    queryKey: ['skills', 'categories'],
    queryFn: skillsApi.getCategories,
    staleTime: 60000,
  })
}

export function useUpdateSkills() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: usersApi.updateSkills,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
      queryClient.invalidateQueries({ queryKey: ['users', 'me'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

export function useOccupations() {
  return useQuery({
    queryKey: ['occupations'],
    queryFn: occupationsApi.list,
    staleTime: 10 * 60 * 1000,
  })
}

export function useSkillsWithProficiency() {
  return useQuery({
    queryKey: ['skills', 'proficiency'],
    queryFn: usersApi.getSkillsWithProficiency,
    staleTime: 5000,
  })
}

export function useUpdateSkillsWithProficiency() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: usersApi.updateSkillsWithProficiency,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
      queryClient.invalidateQueries({ queryKey: ['users', 'me'] })
      queryClient.invalidateQueries({ queryKey: ['skills', 'proficiency'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

export function useUpdateProfile() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: usersApi.updateProfile,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
      queryClient.invalidateQueries({ queryKey: ['users', 'me'] })
    },
  })
}

export function useUploadResume() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: usersApi.uploadResume,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
      queryClient.invalidateQueries({ queryKey: ['users', 'me'] })
    },
  })
}

export function useDeleteResume() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: usersApi.deleteResume,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
      queryClient.invalidateQueries({ queryKey: ['users', 'me'] })
    },
  })
}

export function useStudents() {
  return useQuery({
    queryKey: ['students'],
    queryFn: usersApi.getStudents,
    staleTime: 10000,
  })
}

export function useStudent(studentId: number) {
  return useQuery({
    queryKey: ['students', studentId],
    queryFn: () => usersApi.getStudent(studentId),
    enabled: !!studentId,
  })
}

export function useStudentNotes(studentId: number) {
  return useQuery({
    queryKey: ['notes', 'student', studentId],
    queryFn: () => notesApi.getStudentNotes(studentId),
    enabled: !!studentId,
    refetchInterval: LIVE_REFETCH_MS,
  })
}

export function useCreateNote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: notesApi.create,
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ['notes', 'student', variables.student_id] })
    },
  })
}

export function useMyNotes() {
  return useQuery({
    queryKey: ['notes', 'my'],
    queryFn: notesApi.getMyNotes,
    refetchInterval: LIVE_REFETCH_MS,
  })
}

export function useLearningResourcesForMissingSkills(skillIds: number[]) {
  return useQuery({
    queryKey: ['learning-resources', 'missing', skillIds],
    queryFn: () => careersApi.getResourcesForMissingSkills(skillIds),
    enabled: skillIds.length > 0,
  })
}

export function useInterviews() {
  return useQuery({
    queryKey: ['interviews'],
    queryFn: interviewsApi.list,
    staleTime: 5000,
    refetchInterval: LIVE_REFETCH_MS,
  })
}

export function useScheduleInterview() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: interviewsApi.schedule,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['interviews'] })
      queryClient.invalidateQueries({ queryKey: ['applications'] })
    },
  })
}

export function useUpdateInterview() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ interviewId, data }: { interviewId: number; data: Parameters<typeof interviewsApi.update>[1] }) =>
      interviewsApi.update(interviewId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['interviews'] })
    },
  })
}

export function useCancelInterview() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: interviewsApi.cancel,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['interviews'] })
      queryClient.invalidateQueries({ queryKey: ['applications'] })
    },
  })
}

export function useAnalyticsOverview() {
  return useQuery({
    queryKey: ['analytics', 'overview'],
    queryFn: analyticsApi.getOverview,
    staleTime: 30000,
  })
}

export function useSkillDemand(limit?: number) {
  return useQuery({
    queryKey: ['analytics', 'skill-demand', limit],
    queryFn: () => analyticsApi.getSkillDemand(limit),
    staleTime: 30000,
  })
}

export function useApplicationTrends() {
  return useQuery({
    queryKey: ['analytics', 'application-trends'],
    queryFn: analyticsApi.getApplicationTrends,
    staleTime: 30000,
  })
}

export function useStudentPerformance() {
  return useQuery({
    queryKey: ['analytics', 'student-performance'],
    queryFn: analyticsApi.getStudentPerformance,
    staleTime: 30000,
  })
}

export function useTopEmployers(limit?: number) {
  return useQuery({
    queryKey: ['analytics', 'top-employers', limit],
    queryFn: () => analyticsApi.getTopEmployers(limit),
    staleTime: 30000,
  })
}
