// Concept maps API (Day 20). Errors carry the server's `detail` and `status` (apiRequest).
import { apiRequest } from "./apiClient";

// projectId null lists every map of the user; a number lists one project's maps (another user's
// project is a 404).
export function listMaps({ projectId = null } = {}) {
  const query = projectId === null ? "" : `?project_id=${encodeURIComponent(projectId)}`;
  return apiRequest(`/api/concepts/maps${query}`);
}
