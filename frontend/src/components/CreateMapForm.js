import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Sparkles, AlertCircle, Globe, FileText } from 'lucide-react';
import { API_BASE_URL } from '../config/api';
import { activeProjects, listProjects } from '../services/projectsApi';

// The server explains 422 (nothing found in the chosen sources) and 502 (no concepts came out)
// in `detail`; anything else gets a generic message.
async function errorMessage(response) {
  try {
    const body = await response.json();
    if (typeof body.detail === 'string') return body.detail;
  } catch (parseError) {
    // A non-JSON error page (a proxy or a crash): fall through to the generic message.
  }
  return 'Failed to generate concept map';
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// initialProjectId (Day 20): a project a link asked for (/concept-maps?project=<id>); preselected
// once the projects load if it takes new maps, otherwise "All my documents" with a note.
const CreateMapForm = ({ onMapCreated, onCancel, initialProjectId = null }) => {
  const [topic, setTopic] = useState('');
  const [useWeb, setUseWeb] = useState(true);
  // The user's own toggle of "Your documents": null = not touched since the scope last changed.
  const [documentsChoice, setDocumentsChoice] = useState(null);
  // 'loading' | 'loaded' | 'error': the user's documents (each with project_id and chunks).
  const [documentsLoad, setDocumentsLoad] = useState('loading');
  const [documents, setDocuments] = useState([]);
  // Day 20 (Decision 2A): "" = all my documents, or an active project's id.
  const [projects, setProjects] = useState([]);
  const [projectsLoad, setProjectsLoad] = useState('loading');
  const [scope, setScope] = useState('');
  const [scopeNote, setScopeNote] = useState(null);
  const [maxConcepts, setMaxConcepts] = useState(15);
  const [maxEdges, setMaxEdges] = useState(20);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [progress, setProgress] = useState('');

  useEffect(() => {
    let cancelled = false;
    const loadDocuments = async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/documents`, {
          headers: { 'Authorization': `Bearer ${localStorage.getItem('token')}` }
        });
        if (!response.ok) throw new Error(`GET /documents returned ${response.status}`);
        const rows = await response.json();
        if (cancelled) return;
        setDocuments(Array.isArray(rows) ? rows : []);
        setDocumentsLoad('loaded');
      } catch (loadError) {
        if (!cancelled) setDocumentsLoad('error');
      }
    };
    loadDocuments();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    listProjects()
      .then((data) => {
        if (cancelled) return;
        const active = activeProjects(data);
        setProjects(active);
        setProjectsLoad('ready');
        if (initialProjectId !== null) {
          const available = active.some((p) => p.id === initialProjectId);
          setScope(available ? String(initialProjectId) : '');
          setScopeNote(available ? null : "That project isn't available for new maps, so this map will search all your documents.");
        }
      })
      .catch(() => {
        if (!cancelled) setProjectsLoad('error');
      });
    return () => { cancelled = true; };
  }, [initialProjectId]);

  const pickedProject = projects.find((p) => String(p.id) === scope) || null;
  // Rows without chunks ("Not searchable yet") can't contribute to a map; a project map counts
  // only that project's files.
  const indexedCount = documents.filter(
    (d) => d.chunks > 0 && (pickedProject === null || d.project_id === pickedProject.id)
  ).length;
  // 'loading' | 'ready' | 'none' | 'error' — whether the chosen scope has documents a map can search.
  const documentsState = documentsLoad === 'loaded' ? (indexedCount > 0 ? 'ready' : 'none') : documentsLoad;

  const documentsAvailable = documentsState === 'ready';
  // On whenever the chosen scope has indexed files (picking a project means "use its files"),
  // unless the user switched it off; derived, so it can't lag a render behind the count.
  const useDocuments = documentsAvailable && (documentsChoice ?? true);
  const chooseScope = (value) => {
    setScope(value);
    setScopeNote(null);
    setDocumentsChoice(null);
  };
  const documentsHint = {
    loading: 'Checking your documents…',
    ready: pickedProject
      ? `Search ${plural(indexedCount, 'indexed document')} in ${pickedProject.name}`
      : `Search your ${plural(indexedCount, 'indexed document')}`,
    none: pickedProject ? `No indexed documents in ${pickedProject.name} yet` : 'No indexed documents yet',
    error: "Couldn't load your documents",
  }[documentsState];

  const handleSubmit = async (e) => {
    e.preventDefault();
    
    if (!topic.trim()) {
      setError('Please enter a topic');
      return;
    }

    if (!useWeb && !useDocuments) {
      setError('Please select at least one source (Web or Documents)');
      return;
    }

    setLoading(true);
    setError(null);
    setProgress('🔍 Retrieving context...');

    try {
      const token = localStorage.getItem('token');
      
      const response = await fetch(`${API_BASE_URL}/api/concepts/generate`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        },
        body: JSON.stringify({
          topic: topic.trim(),
          use_web: useWeb,
          use_documents: useDocuments,
          max_concepts: maxConcepts,
          max_edges: maxEdges,
          // The map is kept in this project and searches only its files.
          project_id: pickedProject ? pickedProject.id : null,
        })
      });

      if (!response.ok) {
        throw new Error(await errorMessage(response));
      }

      setProgress('🧠 Extracting concepts...');
      
      const data = await response.json();
      
      setProgress('✅ Concept map created!');
      
      // Call parent callback
      setTimeout(() => {
        onMapCreated(data);
      }, 500);

    } catch (err) {
      setError(err.message);
      console.error('Error generating map:', err);
    } finally {
      setLoading(false);
      setProgress('');
    }
  };

  return (
    <div className="glass border border-border/50 rounded-2xl p-8">
      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Topic Input */}
        <div>
          <label className="block text-sm font-medium text-foreground mb-2">
            📚 Topic <span className="text-red-400">*</span>
          </label>
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="e.g., Neural Networks, Quantum Computing, Photosynthesis"
            className="w-full px-4 py-3 rounded-lg bg-white/5 border border-border/50 text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary transition-all"
            disabled={loading}
            maxLength={500}
          />
          <p className="text-xs text-muted-foreground mt-2">
            Enter any topic you want to learn about
          </p>
        </div>

        {/* Source Selection */}
        <div>
          <label className="block text-sm font-medium text-foreground mb-3">
            🔍 Sources
          </label>
          
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <button
              type="button"
              onClick={() => setUseWeb(!useWeb)}
              disabled={loading}
              className={`
                p-4 rounded-lg border-2 transition-all text-left
                ${useWeb
                  ? 'border-primary bg-primary/10'
                  : 'border-border/30 hover:border-border/50 bg-white/5'
                }
              `}
            >
              <div className="flex items-start gap-3">
                <input
                  type="checkbox"
                  checked={useWeb}
                  onChange={() => {}}
                  disabled={loading}
                  className="mt-1"
                />
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-1">
                    <Globe className="w-5 h-5 text-blue-400" />
                    <span className="font-medium text-foreground">Web Search</span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Search online for information
                  </p>
                </div>
              </div>
            </button>

            <button
              type="button"
              onClick={() => setDocumentsChoice(!useDocuments)}
              disabled={loading || !documentsAvailable}
              aria-pressed={useDocuments}
              className={`
                p-4 rounded-lg border-2 transition-all text-left disabled:cursor-not-allowed
                ${useDocuments
                  ? 'border-primary bg-primary/10'
                  : 'border-border/30 hover:border-border/50 bg-white/5'
                }
                ${documentsAvailable ? '' : 'opacity-60'}
              `}
            >
              <div className="flex items-start gap-3">
                <input
                  type="checkbox"
                  checked={useDocuments}
                  onChange={() => {}}
                  disabled={loading || !documentsAvailable}
                  className="mt-1"
                  aria-label="Use your documents"
                />
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-1">
                    <FileText className="w-5 h-5 text-emerald-400" />
                    <span className="font-medium text-foreground">Your documents</span>
                  </div>
                  <p className="text-xs text-muted-foreground">{documentsHint}</p>
                </div>
              </div>
            </button>
          </div>
          {/* Outside the card: a link inside a disabled button can't be clicked. */}
          {documentsState === 'none' && !pickedProject && (
            <p className="text-xs text-muted-foreground mt-2">
              <Link to="/documents" className="underline hover:text-foreground">
                Upload a document first
              </Link>{' '}
              to build maps from your own material.
            </p>
          )}
          {documentsState === 'none' && pickedProject && (
            <p className="text-xs text-muted-foreground mt-2">
              <Link to={`/projects/${pickedProject.id}`} className="underline hover:text-foreground">
                Add files to {pickedProject.name}
              </Link>{' '}
              to build maps from them.
            </p>
          )}

          {/* Day 20: which documents "Your documents" means, and where the map is kept. */}
          <div className="mt-4">
            <label htmlFor="map-scope" className="block text-sm font-medium text-foreground mb-2">
              Search in
            </label>
            <select
              id="map-scope"
              value={scope}
              onChange={(e) => chooseScope(e.target.value)}
              disabled={loading || projectsLoad !== 'ready'}
              className="w-full px-4 py-3 rounded-lg bg-[#1F2937] border border-border/50 text-foreground focus:outline-none focus:ring-2 focus:ring-primary transition-all disabled:opacity-60"
            >
              <option value="">All my documents</option>
              {projects.map((p) => (
                <option key={p.id} value={String(p.id)}>{p.name}</option>
              ))}
            </select>
            <p className="text-xs text-muted-foreground mt-2">
              {projectsLoad === 'loading' && 'Loading your projects…'}
              {projectsLoad === 'error' && "Couldn't load your projects, so this map will search all your documents."}
              {projectsLoad === 'ready' && (scopeNote
                ? scopeNote
                : pickedProject
                  ? `The map is kept in ${pickedProject.name} and searches only its files.`
                  : 'Every document you uploaded, in any project.')}
            </p>
          </div>
        </div>

        {/* Advanced Settings */}
        <details className="group">
          <summary className="cursor-pointer list-none">
            <div className="p-4 rounded-lg bg-white/5 border border-border/30 hover:border-border/50 transition-all">
              <span className="text-sm font-medium text-foreground">⚙️ Advanced Settings</span>
            </div>
          </summary>
          
          <div className="mt-4 space-y-4 p-4 rounded-lg bg-white/5 border border-border/30">
            {/* Max Concepts Slider */}
            <div>
              <label className="block text-sm font-medium text-foreground mb-2">
                Max Concepts
              </label>
              <div className="flex items-center gap-4">
                <input
                  type="range"
                  min="5"
                  max="30"
                  value={maxConcepts}
                  onChange={(e) => setMaxConcepts(Number(e.target.value))}
                  disabled={loading}
                  className="flex-1"
                />
                <div className="w-12 h-12 flex items-center justify-center rounded-lg bg-primary/10 border border-primary/20">
                  <span className="text-lg font-bold text-primary">{maxConcepts}</span>
                </div>
              </div>
              <div className="flex justify-between text-xs text-muted-foreground mt-2">
                <span>5</span>
                <span>30</span>
              </div>
            </div>

            {/* Max Edges Slider */}
            <div>
              <label className="block text-sm font-medium text-foreground mb-2">
                Max Connections
              </label>
              <div className="flex items-center gap-4">
                <input
                  type="range"
                  min="5"
                  max="50"
                  value={maxEdges}
                  onChange={(e) => setMaxEdges(Number(e.target.value))}
                  disabled={loading}
                  className="flex-1"
                />
                <div className="w-12 h-12 flex items-center justify-center rounded-lg bg-primary/10 border border-primary/20">
                  <span className="text-lg font-bold text-primary">{maxEdges}</span>
                </div>
              </div>
              <div className="flex justify-between text-xs text-muted-foreground mt-2">
                <span>5</span>
                <span>50</span>
              </div>
            </div>
          </div>
        </details>

        {/* Error Display */}
        {error && (
          <div className="p-4 rounded-lg bg-red-500/10 border border-red-500/20 flex items-start gap-3">
            <AlertCircle className="w-5 h-5 text-red-400 flex-shrink-0 mt-0.5" />
            <div role="alert">
              <p className="text-sm text-red-400 font-medium">Error</p>
              <p className="text-sm text-red-400/80">{error}</p>
            </div>
          </div>
        )}

        {/* Progress Display */}
        {loading && progress && (
          <div className="p-4 rounded-lg bg-primary/10 border border-primary/20 flex items-center gap-3">
            <div className="w-5 h-5 border-2 border-primary border-t-transparent rounded-full animate-spin"></div>
            <span className="text-sm text-primary">{progress}</span>
          </div>
        )}

        {/* Action Buttons */}
        <div className="flex gap-3">
          <button
            type="button"
            onClick={onCancel}
            disabled={loading}
            className="flex-1 px-6 py-4 rounded-lg bg-white/5 border border-border/50 text-foreground font-medium hover:bg-white/10 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={loading}
            className="flex-1 flex items-center justify-center gap-2 px-6 py-4 bg-gradient-to-r from-[#7C3AED] to-[#3B82F6] text-white rounded-lg font-medium hover:opacity-90 transition-all disabled:opacity-50 disabled:cursor-not-allowed shadow-lg shadow-primary/20"
          >
            {loading ? (
              <>
                <div className="w-5 h-5 border-2 border-white border-t-transparent rounded-full animate-spin"></div>
                <span>Generating...</span>
              </>
            ) : (
              <>
                <Sparkles className="w-5 h-5" />
                <span>Generate Map</span>
              </>
            )}
          </button>
        </div>

        {/* Info Box */}
        {!loading && (
          <div className="text-center">
            <p className="text-sm text-muted-foreground">
              ⏱️ Generation typically takes 15-30 seconds
            </p>
          </div>
        )}
      </form>
    </div>
  );
};

export default CreateMapForm;
