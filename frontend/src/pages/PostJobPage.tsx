import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useCreateJob, useUpdateJob, useMyJobs, useSkills, useOccupations } from '@/hooks/useRealTime'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Label } from '@/components/ui/label'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Loader2, Check, ArrowLeft } from 'lucide-react'
import { Link } from 'react-router-dom'

// YYYY-MM-DD in the browser's time zone (toISOString would give the UTC date,
// which is already tomorrow on a US evening)
function localDateString(date: Date) {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function PostJobPage() {
  const navigate = useNavigate()
  const { jobId } = useParams()
  const editingId = jobId ? Number(jobId) : null
  const { data: allSkills, isLoading: skillsLoading } = useSkills()
  const { data: occupations } = useOccupations()
  const { data: myJobs, isLoading: myJobsLoading } = useMyJobs()
  const createJob = useCreateJob()
  const updateJob = useUpdateJob()
  const editingJob = editingId ? myJobs?.find(j => j.id === editingId) : undefined
  const saving = createJob.isPending || updateJob.isPending
  const [isActive, setIsActive] = useState(true)

  const [formData, setFormData] = useState({
    title: '',
    description: '',
    location: '',
    salary_min: '',
    salary_max: '',
    job_type: 'Full-time',
    experience_level: 'Entry Level',
    deadline: '',
    onet_soc_code: ''
  })

  const [selectedSkills, setSelectedSkills] = useState<number[]>([])
  const [loadedJobId, setLoadedJobId] = useState<number | null>(null)

  // Fill the form once when editing an existing job
  useEffect(() => {
    if (!editingJob || loadedJobId === editingJob.id) return
    setFormData({
      title: editingJob.title,
      description: editingJob.description,
      location: editingJob.location || '',
      salary_min: editingJob.salary_min != null ? String(editingJob.salary_min) : '',
      salary_max: editingJob.salary_max != null ? String(editingJob.salary_max) : '',
      job_type: editingJob.job_type || 'Full-time',
      experience_level: editingJob.experience_level || 'Entry Level',
      deadline: editingJob.deadline ? editingJob.deadline.slice(0, 10) : '',
      onet_soc_code: editingJob.onet_soc_code || '',
    })
    setSelectedSkills(editingJob.required_skills?.map(s => s.id) || [])
    setIsActive(editingJob.is_active)
    setLoadedJobId(editingJob.id)
  }, [editingJob, loadedJobId])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    
    const payload = {
        title: formData.title,
        description: formData.description,
        location: formData.location || undefined,
        salary_min: formData.salary_min ? parseInt(formData.salary_min) : undefined,
        salary_max: formData.salary_max ? parseInt(formData.salary_max) : undefined,
        job_type: formData.job_type,
        experience_level: formData.experience_level,
        // A date-only deadline means "open through the end of that day"
        deadline: formData.deadline ? `${formData.deadline}T23:59:59` : null,
        onet_soc_code: formData.onet_soc_code || null,
        required_skill_ids: selectedSkills
    }
    try {
      if (editingId) {
        await updateJob.mutateAsync({ jobId: editingId, data: { ...payload, is_active: isActive } })
      } else {
        await createJob.mutateAsync(payload)
      }
      navigate('/my-jobs')
    } catch (error) {
      console.error('Failed to save job:', error)
    }
  }

  const toggleSkill = (skillId: number) => {
    setSelectedSkills(prev => 
      prev.includes(skillId)
        ? prev.filter(id => id !== skillId)
        : [...prev, skillId]
    )
  }

  const technicalSkills = allSkills?.filter(s => s.is_technical) || []
  const softSkills = allSkills?.filter(s => !s.is_technical) || []

  if (editingId && myJobsLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </div>
    )
  }

  if (editingId && !editingJob) {
    return (
      <div className="max-w-4xl mx-auto py-12 text-center space-y-4">
        <p className="text-muted-foreground">This job doesn't exist or isn't yours.</p>
        <Link to="/my-jobs"><Button variant="outline">Back to Jobs</Button></Link>
      </div>
    )
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div className="flex items-center gap-4">
        <Link to="/my-jobs">
          <Button variant="ghost" size="sm">
            <ArrowLeft className="w-4 h-4 mr-2" />
            Back to Jobs
          </Button>
        </Link>
        <div>
          <h1 className="text-3xl font-bold">{editingId ? 'Edit Job' : 'Post New Job'}</h1>
          <p className="text-muted-foreground">
            {editingId ? 'Update this IT job posting' : 'Create a new IT job posting'}
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle>Job Details</CardTitle>
            <CardDescription>Basic information about the position</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="title">Job Title *</Label>
              <Input
                id="title"
                value={formData.title}
                onChange={(e) => setFormData({ ...formData, title: e.target.value })}
                placeholder="e.g., Senior Software Developer"
                required
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="description">Job Description *</Label>
              <Textarea
                id="description"
                value={formData.description}
                onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                placeholder="Describe the role, responsibilities, and what you're looking for..."
                rows={6}
                required
              />
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="location">Location</Label>
                <Input
                  id="location"
                  value={formData.location}
                  onChange={(e) => setFormData({ ...formData, location: e.target.value })}
                  placeholder="e.g., San Francisco, CA or Remote"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="job_type">Job Type</Label>
                <select
                  id="job_type"
                  value={formData.job_type}
                  onChange={(e) => setFormData({ ...formData, job_type: e.target.value })}
                  className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                >
                  <option>Full-time</option>
                  <option>Part-time</option>
                  <option>Contract</option>
                  <option>Internship</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-4">
              <div className="space-y-2">
                <Label htmlFor="salary_min">Salary Min ($)</Label>
                <Input
                  id="salary_min"
                  type="number"
                  value={formData.salary_min}
                  onChange={(e) => setFormData({ ...formData, salary_min: e.target.value })}
                  placeholder="80000"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="salary_max">Salary Max ($)</Label>
                <Input
                  id="salary_max"
                  type="number"
                  value={formData.salary_max}
                  onChange={(e) => setFormData({ ...formData, salary_max: e.target.value })}
                  placeholder="120000"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="experience_level">Experience Level</Label>
                <select
                  id="experience_level"
                  value={formData.experience_level}
                  onChange={(e) => setFormData({ ...formData, experience_level: e.target.value })}
                  className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                >
                  <option>Entry Level</option>
                  <option>Mid Level</option>
                  <option>Senior Level</option>
                  <option>Lead/Principal</option>
                </select>
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="onet_soc_code">Occupation (O*NET)</Label>
              <select
                id="onet_soc_code"
                value={formData.onet_soc_code}
                onChange={(e) => setFormData({ ...formData, onet_soc_code: e.target.value })}
                className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
              >
                <option value="">Not specified</option>
                {occupations?.map(occ => (
                  <option key={occ.soc_code} value={occ.soc_code}>
                    {occ.title} ({occ.soc_code})
                  </option>
                ))}
              </select>
              <p className="text-xs text-muted-foreground">
                Optional. The IT occupation this role falls under.
              </p>
            </div>

            <div className="space-y-2">
              <Label htmlFor="deadline">Application Deadline</Label>
              <Input
                id="deadline"
                type="date"
                value={formData.deadline}
                min={editingId ? undefined : localDateString(new Date())}
                onChange={(e) => setFormData({ ...formData, deadline: e.target.value })}
              />
              <p className="text-xs text-muted-foreground">
                Optional. Students can't apply after this date.
              </p>
            </div>

            {editingId && (
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={isActive}
                  onChange={(e) => setIsActive(e.target.checked)}
                  className="h-4 w-4"
                />
                Posting is open (untick to hide it from students without deleting it)
              </label>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Required Skills</CardTitle>
            <CardDescription>
              Select skills required for this position. Technical skills have 2x matching weight.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-6">
            {skillsLoading ? (
              <div className="flex items-center justify-center py-8">
                <Loader2 className="w-8 h-8 animate-spin text-primary" />
              </div>
            ) : (
              <>
                <div>
                  <h3 className="font-medium mb-3">Technical Skills</h3>
                  <div className="flex flex-wrap gap-2">
                    {technicalSkills.map(skill => (
                      <Badge
                        key={skill.id}
                        variant={selectedSkills.includes(skill.id) ? 'default' : 'outline'}
                        className="cursor-pointer hover:bg-primary/80 transition-colors"
                        onClick={() => toggleSkill(skill.id)}
                      >
                        {skill.name}
                        {selectedSkills.includes(skill.id) && (
                          <Check className="w-3 h-3 ml-1" />
                        )}
                      </Badge>
                    ))}
                  </div>
                </div>

                <div>
                  <h3 className="font-medium mb-3">Soft Skills</h3>
                  <div className="flex flex-wrap gap-2">
                    {softSkills.map(skill => (
                      <Badge
                        key={skill.id}
                        variant={selectedSkills.includes(skill.id) ? 'secondary' : 'outline'}
                        className="cursor-pointer hover:bg-secondary/80 transition-colors"
                        onClick={() => toggleSkill(skill.id)}
                      >
                        {skill.name}
                        {selectedSkills.includes(skill.id) && (
                          <Check className="w-3 h-3 ml-1" />
                        )}
                      </Badge>
                    ))}
                  </div>
                </div>

                <p className="text-sm text-muted-foreground">
                  Selected: {selectedSkills.length} skills
                </p>
              </>
            )}
          </CardContent>
        </Card>

        <div className="flex gap-4">
          <Button 
            type="submit" 
            disabled={saving || !formData.title || !formData.description}
            className="gap-2"
          >
            {saving ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : null}
            {saving ? 'Saving...' : editingId ? 'Save Changes' : 'Post Job'}
          </Button>
          <Link to="/my-jobs">
            <Button variant="outline">Cancel</Button>
          </Link>
        </div>
      </form>
    </div>
  )
}
