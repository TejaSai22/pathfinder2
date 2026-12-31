import { ReactNode, useEffect, useMemo, useState } from 'react'
import { useSkillGap, useLearningResourcesForMissingSkills } from '@/hooks/useRealTime'
import { EntityCard } from '@/components/shared/EntityCard'
import { SkillGapChart } from '@/components/shared/SkillGapChart'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Badge } from '@/components/ui/badge'
import { Search, Loader2, Filter, X, BookOpen, ExternalLink, GraduationCap, Clock } from 'lucide-react'
import { JobWithMatch } from '@/lib/api'

interface JobFeedProps {
  jobs?: JobWithMatch[]
  isLoading?: boolean
  /** Who is looking: the student themselves, or their advisor in Shadow Mode */
  viewer?: 'student' | 'advisor'
  /** Whose skills the skill gap is measured against (omit for the logged-in user) */
  candidateId?: number
  feedHeader?: ReactNode
  renderActions?: (job: JobWithMatch) => ReactNode
  onSelectJob?: (job: JobWithMatch | null) => void
}

/**
 * The student job feed: search, filters, ranked job cards, skill gap chart and
 * learning resources. Students see it on their dashboard; advisors see the same
 * component for a chosen student in Shadow Mode.
 */
export function JobFeed({
  jobs,
  isLoading,
  viewer = 'student',
  candidateId,
  feedHeader,
  renderActions,
  onSelectJob,
}: JobFeedProps) {
  const [searchTerm, setSearchTerm] = useState('')
  const [selectedJob, setSelectedJob] = useState<JobWithMatch | null>(null)
  const [showFilters, setShowFilters] = useState(false)
  const [salaryFilter, setSalaryFilter] = useState<string>('all')
  const [locationFilter, setLocationFilter] = useState<string>('all')
  const [experienceFilter, setExperienceFilter] = useState<string>('all')
  const [matchFilter, setMatchFilter] = useState<string>('all')

  // A different student means a different feed: start fresh
  useEffect(() => {
    setSelectedJob(null)
  }, [candidateId])

  const selectJob = (job: JobWithMatch | null) => {
    setSelectedJob(job)
    onSelectJob?.(job)
  }

  const { data: skillGap } = useSkillGap(selectedJob?.id || 0, candidateId)

  const missingSkillIds = useMemo(() => {
    if (!skillGap) return []
    const missingTechnical = skillGap.missing_technical_skills || []
    const missingSoft = skillGap.missing_soft_skills || []
    return [...missingTechnical, ...missingSoft].map(s => s.id)
  }, [skillGap])

  const { data: learningResources } = useLearningResourcesForMissingSkills(missingSkillIds)

  const filteredJobs = jobs?.filter(job => {
    const matchesSearch = job.title.toLowerCase().includes(searchTerm.toLowerCase()) ||
      job.description.toLowerCase().includes(searchTerm.toLowerCase())
    
    const matchesSalary = salaryFilter === 'all' ||
      (salaryFilter === '50k' && (job.salary_min || 0) >= 50000) ||
      (salaryFilter === '75k' && (job.salary_min || 0) >= 75000) ||
      (salaryFilter === '100k' && (job.salary_min || 0) >= 100000) ||
      (salaryFilter === '125k' && (job.salary_min || 0) >= 125000)
    
    const jobCity = job.location?.split(',')[0]?.trim() || ''
    const matchesLocation = locationFilter === 'all' || 
      jobCity.toLowerCase().includes(locationFilter.toLowerCase()) ||
      (locationFilter === 'remote' && job.location?.toLowerCase().includes('remote'))
    
    const matchesExperience = experienceFilter === 'all' || 
      job.experience_level?.toLowerCase().includes(experienceFilter.toLowerCase())
    
    const matchesMatchScore = matchFilter === 'all' ||
      (matchFilter === '90' && (job.match_score || 0) >= 90) ||
      (matchFilter === '75' && (job.match_score || 0) >= 75) ||
      (matchFilter === '50' && (job.match_score || 0) >= 50)
    
    return matchesSearch && matchesSalary && matchesLocation && matchesExperience && matchesMatchScore
  })

  const clearFilters = () => {
    setSalaryFilter('all')
    setLocationFilter('all')
    setExperienceFilter('all')
    setMatchFilter('all')
  }

  const activeFilterCount = [salaryFilter, locationFilter, experienceFilter, matchFilter].filter(f => f !== 'all').length

  return (
    <>
      <div className="space-y-4">
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-muted-foreground w-4 h-4" />
            <Input
              placeholder="Search jobs..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="pl-10"
            />
          </div>
          <Button 
            variant={showFilters ? "default" : "outline"} 
            onClick={() => setShowFilters(!showFilters)}
            className="gap-2"
          >
            <Filter className="w-4 h-4" />
            Filters
            {activeFilterCount > 0 && (
              <span className="bg-primary-foreground text-primary rounded-full w-5 h-5 text-xs flex items-center justify-center">
                {activeFilterCount}
              </span>
            )}
          </Button>
        </div>

        {showFilters && (
          <Card className="p-4">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-medium">Filter Jobs</h3>
              {activeFilterCount > 0 && (
                <Button variant="ghost" size="sm" onClick={clearFilters} className="gap-1 text-xs">
                  <X className="w-3 h-3" /> Clear All
                </Button>
              )}
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              <div className="space-y-2">
                <label className="text-sm font-medium">Min Salary</label>
                <Select value={salaryFilter} onValueChange={setSalaryFilter}>
                  <SelectTrigger>
                    <SelectValue placeholder="Any Salary" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">Any Salary</SelectItem>
                    <SelectItem value="50k">$50k+</SelectItem>
                    <SelectItem value="75k">$75k+</SelectItem>
                    <SelectItem value="100k">$100k+</SelectItem>
                    <SelectItem value="125k">$125k+</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium">Location</label>
                <Select value={locationFilter} onValueChange={setLocationFilter}>
                  <SelectTrigger>
                    <SelectValue placeholder="Any Location" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">Any Location</SelectItem>
                    <SelectItem value="remote">Remote</SelectItem>
                    <SelectItem value="dallas">Dallas</SelectItem>
                    <SelectItem value="fort worth">Fort Worth</SelectItem>
                    <SelectItem value="austin">Austin</SelectItem>
                    <SelectItem value="plano">Plano</SelectItem>
                    <SelectItem value="irving">Irving</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium">Experience</label>
                <Select value={experienceFilter} onValueChange={setExperienceFilter}>
                  <SelectTrigger>
                    <SelectValue placeholder="Any Level" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">Any Level</SelectItem>
                    <SelectItem value="entry">Entry Level</SelectItem>
                    <SelectItem value="mid">Mid Level</SelectItem>
                    <SelectItem value="senior">Senior Level</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <label className="text-sm font-medium">Match Score</label>
                <Select value={matchFilter} onValueChange={setMatchFilter}>
                  <SelectTrigger>
                    <SelectValue placeholder="Any Match" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">Any Match</SelectItem>
                    <SelectItem value="90">90%+ Match</SelectItem>
                    <SelectItem value="75">75%+ Match</SelectItem>
                    <SelectItem value="50">50%+ Match</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
          </Card>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="space-y-4">
          {feedHeader ?? <h2 className="text-xl font-semibold">Job Feed</h2>}
          
          {isLoading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="w-8 h-8 animate-spin text-primary" />
            </div>
          ) : filteredJobs?.length === 0 ? (
            <Card className="p-6 text-center text-muted-foreground">
              No jobs found matching your criteria
            </Card>
          ) : (
            <div className="space-y-4">
              {filteredJobs?.map(job => (
                <EntityCard
                  key={job.id}
                  type="job"
                  title={job.title}
                  description={job.description}
                  matchScore={job.match_score}
                  location={job.location}
                  salary={{ min: job.salary_min, max: job.salary_max }}
                  jobType={job.job_type}
                  experienceLevel={job.experience_level}
                  deadline={job.deadline || undefined}
                  skills={job.required_skills}
                  onClick={() => selectJob(job)}
                  className={selectedJob?.id === job.id ? 'ring-2 ring-primary' : ''}
                  actions={renderActions?.(job)}
                />
              ))}
            </div>
          )}
        </div>

        <div className="space-y-4">
          <h2 className="text-xl font-semibold">Skill Gap Visualization</h2>
          {selectedJob && skillGap ? (
            <SkillGapChart 
              data={skillGap} 
              title={`Match: ${selectedJob.title}`}
              candidateLabel={viewer === 'advisor' ? "Student's Skills" : 'Your Skills'}
            />
          ) : (
            <Card className="p-6 text-center text-muted-foreground h-96 flex items-center justify-center">
              <div>
                <p className="mb-2">{viewer === 'advisor' ? "Select a job to see the student's skill gap" : 'Select a job to see your skill gap analysis'}</p>
                <p className="text-sm">{viewer === 'advisor' ? 'Click on any job card to visualize their match' : 'Click on any job card to visualize how your skills compare'}</p>
              </div>
            </Card>
          )}

          {selectedJob && learningResources && learningResources.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <GraduationCap className="w-5 h-5" />
                  Recommended Learning Resources
                </CardTitle>
                <CardDescription>
                  {viewer === 'advisor'
                    ? 'Courses and certifications that would close this skill gap'
                    : 'Courses and certifications to help you close your skill gaps'}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {learningResources.slice(0, 5).map(resource => (
                  <a
                    key={resource.id}
                    href={resource.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="block p-3 rounded-lg border hover:bg-muted/50 transition-colors"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex-1">
                        <div className="flex items-center gap-2">
                          <BookOpen className="w-4 h-4 text-primary" />
                          <span className="font-medium">{resource.title}</span>
                        </div>
                        <div className="flex items-center gap-2 mt-1 text-sm text-muted-foreground">
                          <span>{resource.provider}</span>
                          {resource.estimated_hours && (
                            <>
                              <span>•</span>
                              <span className="flex items-center gap-1">
                                <Clock className="w-3 h-3" />
                                {resource.estimated_hours}h
                              </span>
                            </>
                          )}
                          {resource.difficulty_level && (
                            <>
                              <span>•</span>
                              <Badge variant="outline" className="text-xs">
                                {resource.difficulty_level}
                              </Badge>
                            </>
                          )}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {resource.is_free && (
                          <Badge variant="secondary" className="text-xs">Free</Badge>
                        )}
                        <ExternalLink className="w-4 h-4 text-muted-foreground" />
                      </div>
                    </div>
                  </a>
                ))}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

    </>
  )
}
