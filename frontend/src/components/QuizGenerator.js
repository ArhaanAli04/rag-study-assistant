import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Sparkles, AlertCircle, Zap, BookOpen, Brain } from "lucide-react";
import { activeProjects, listProjects } from "../services/projectsApi";

// The server refuses longer topics (app/schemas/quiz.py).
export const QUIZ_TOPIC_MAX = 200;

// initialProjectId: a project a link asked for (/quiz?project=<id>); preselected once the projects
// load if it can be quizzed, otherwise General knowledge with a note (Day 20).
export default function QuizGenerator({ onGenerate, loading, error, initialProjectId = null }) {
  const [topic, setTopic] = useState("");
  const [numQuestions, setNumQuestions] = useState(5);
  const [difficulty, setDifficulty] = useState("medium");

  // Day 20: "General knowledge" ("") or one of the user's active projects.
  const [projects, setProjects] = useState([]);
  const [projectsState, setProjectsState] = useState("loading"); // loading | ready | error
  const [projectId, setProjectId] = useState("");
  const [projectNote, setProjectNote] = useState(null);

  useEffect(() => {
    let cancelled = false;
    listProjects()
      .then((data) => {
        if (cancelled) return;
        const active = activeProjects(data);
        setProjects(active);
        setProjectsState("ready");
        if (initialProjectId !== null) {
          const available = active.some((p) => p.id === initialProjectId);
          setProjectId(available ? String(initialProjectId) : "");
          setProjectNote(available ? null : "That project isn't available, so this quiz will use General knowledge.");
        }
      })
      .catch(() => {
        if (!cancelled) setProjectsState("error");
      });
    return () => { cancelled = true; };
  }, [initialProjectId]);

  const pickedProject = projects.find((p) => String(p.id) === projectId) || null;

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!topic.trim()) {
      return;
    }
    onGenerate(topic.trim(), numQuestions, difficulty, pickedProject ? pickedProject.id : null);
  };

  const difficultyOptions = [
    { value: "easy", label: "Easy", icon: BookOpen, color: "text-green-500" },
    { value: "medium", label: "Medium", icon: Brain, color: "text-yellow-500" },
    { value: "hard", label: "Hard", icon: Zap, color: "text-red-500" },
  ];

  return (
    <div className="glass border border-border/50 rounded-2xl p-8">
      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Topic Input */}
        <div>
          <label className="block text-sm font-medium text-foreground mb-2">
            Topic <span className="text-destructive">*</span>
          </label>
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="e.g., Machine Learning, Python Programming, Data Structures"
            className="w-full px-4 py-3 rounded-lg bg-white/5 border border-border/50 text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary transition-all"
            disabled={loading}
            maxLength={QUIZ_TOPIC_MAX}
            required
          />
          <p className="text-xs text-muted-foreground mt-2">
            Enter any topic you want to be quizzed on
          </p>
        </div>

        {/* Day 20: a quiz from one project's files, or from general knowledge. */}
        <div>
          <label htmlFor="quiz-source" className="block text-sm font-medium text-foreground mb-2">
            Questions from
          </label>
          <select
            id="quiz-source"
            value={projectId}
            onChange={(e) => { setProjectId(e.target.value); setProjectNote(null); }}
            disabled={loading || projectsState !== "ready"}
            className="w-full px-4 py-3 rounded-lg bg-[#1F2937] border border-border/50 text-foreground focus:outline-none focus:ring-2 focus:ring-primary transition-all disabled:opacity-60"
          >
            <option value="">General knowledge</option>
            {projects.map((p) => (
              <option key={p.id} value={String(p.id)}>{p.name}</option>
            ))}
          </select>
          <p className="text-xs text-muted-foreground mt-2" role="status">
            {projectsState === "loading" && "Loading your projects…"}
            {projectsState === "error" && "Couldn't load your projects, so only General knowledge is available."}
            {projectsState === "ready" && (projectNote
              ? projectNote
              : pickedProject
                ? `Questions only from the files in ${pickedProject.name}; you'll see which files and pages were used.`
                : "Questions from general knowledge, not your files.")}
          </p>
          {projectsState === "ready" && projects.length === 0 && (
            <p className="text-xs text-muted-foreground mt-1">
              <Link to="/projects" className="underline hover:text-foreground">Create a project</Link>{" "}
              to be quizzed on a course's files.
            </p>
          )}
        </div>

        {/* Difficulty Selection */}
        <div>
          <label className="block text-sm font-medium text-foreground mb-3">
            Difficulty Level
          </label>
          <div className="grid grid-cols-3 gap-3">
            {difficultyOptions.map((option) => {
              const Icon = option.icon;
              return (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => setDifficulty(option.value)}
                  disabled={loading}
                  className={`
                    p-4 rounded-lg border-2 transition-all
                    ${difficulty === option.value
                      ? 'border-primary bg-primary/10'
                      : 'border-border/30 hover:border-border/50 bg-white/5'
                    }
                  `}
                >
                  <Icon className={`w-6 h-6 mx-auto mb-2 ${option.color}`} />
                  <span className="text-sm font-medium text-foreground block">
                    {option.label}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Number of Questions */}
        <div>
          <label className="block text-sm font-medium text-foreground mb-2">
            Number of Questions
          </label>
          <div className="flex items-center gap-4">
            <input
              type="range"
              min="3"
              max="10"
              value={numQuestions}
              onChange={(e) => setNumQuestions(parseInt(e.target.value))}
              className="flex-1"
              disabled={loading}
            />
            <div className="w-12 h-12 flex items-center justify-center rounded-lg bg-primary/10 border border-primary/20">
              <span className="text-lg font-bold text-primary">{numQuestions}</span>
            </div>
          </div>
          <div className="flex justify-between text-xs text-muted-foreground mt-2">
            <span>3 questions</span>
            <span>10 questions</span>
          </div>
        </div>


        {/* Error Message */}
        {error && (
          <div className="p-4 rounded-lg bg-destructive/10 border border-destructive/20 flex items-start gap-3">
            <AlertCircle className="w-5 h-5 text-destructive flex-shrink-0 mt-0.5" />
            <div>
              <p className="text-sm text-destructive font-medium">Error</p>
              <p className="text-sm text-destructive/80">{error}</p>
            </div>
          </div>
        )}

        {/* Generate Button */}
        <button
          type="submit"
          disabled={loading || !topic.trim()}
          className="w-full flex items-center justify-center gap-2 px-6 py-4 bg-gradient-to-r from-[#7C3AED] to-[#3B82F6] text-white rounded-lg font-medium hover:opacity-90 transition-all disabled:opacity-50 disabled:cursor-not-allowed shadow-lg shadow-primary/20"
        >
          {loading ? (
            <>
              <div className="w-5 h-5 border-2 border-white border-t-transparent rounded-full animate-spin"></div>
              <span>Generating Quiz...</span>
            </>
          ) : (
            <>
              <Sparkles className="w-5 h-5" />
              <span>Generate Quiz</span>
            </>
          )}
        </button>
      </form>
    </div>
  );
}
