import { useState } from 'react'
import { useAuth } from '@/hooks/useAuth'
import { useJobs, useCreateApplication, useMyApplications } from '@/hooks/useRealTime'
import { JobFeed } from '@/components/shared/JobFeed'
import { ProfileCompletionCard } from '@/components/shared/ProfileCompletionCard'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from '@/components/ui/dialog'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { JobWithMatch } from '@/lib/api'

export function StudentDashboard() {
  const { user } = useAuth()
  const { data: jobs, isLoading: jobsLoading } = useJobs()
  const { data: applications } = useMyApplications()
  const [selectedJob, setSelectedJob] = useState<JobWithMatch | null>(null)
  const [showApplyModal, setShowApplyModal] = useState(false)
  const [coverLetter, setCoverLetter] = useState('')
  
  const createApplication = useCreateApplication()

  const appliedJobIds = new Set(applications?.map(a => a.job_id) || [])

  const handleApply = async () => {
    if (!selectedJob) return
    
    try {
      await createApplication.mutateAsync({
        job_id: selectedJob.id,
        cover_letter: coverLetter
      })
      setShowApplyModal(false)
      setCoverLetter('')
    } catch (error) {
      console.error('Failed to apply:', error)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold">Welcome, {user?.profile?.first_name || 'Student'}!</h1>
          <p className="text-muted-foreground">Find IT jobs that match your skills</p>
        </div>
      </div>

      <ProfileCompletionCard />

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium">Jobs Matched</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{jobs?.length || 0}</div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium">Applications</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{applications?.length || 0}</div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium">Skills Listed</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{user?.skills?.length || 0}</div>
          </CardContent>
        </Card>
      </div>

      <JobFeed
        jobs={jobs}
        isLoading={jobsLoading}
        onSelectJob={setSelectedJob}
        renderActions={(job) =>
          appliedJobIds.has(job.id) ? (
            <Button variant="secondary" size="sm" disabled>
              Applied
            </Button>
          ) : (
            <Button
              size="sm"
              onClick={(e) => {
                e.stopPropagation()
                setSelectedJob(job)
                setShowApplyModal(true)
              }}
            >
              Apply Now
            </Button>
          )
        }
      />

      <Dialog open={showApplyModal} onOpenChange={setShowApplyModal}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Apply to {selectedJob?.title}</DialogTitle>
            <DialogDescription>
              Your match score: {selectedJob?.match_score}%
            </DialogDescription>
          </DialogHeader>
          
          <div className="space-y-4">
            <div>
              <label className="text-sm font-medium">Cover Letter (Optional)</label>
              <Textarea
                placeholder="Tell the employer why you're a great fit for this role..."
                value={coverLetter}
                onChange={(e) => setCoverLetter(e.target.value)}
                className="mt-2"
                rows={6}
              />
            </div>
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => setShowApplyModal(false)}>
              Cancel
            </Button>
            <Button 
              onClick={handleApply}
              disabled={createApplication.isPending}
            >
              {createApplication.isPending ? 'Submitting...' : 'Submit Application'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
