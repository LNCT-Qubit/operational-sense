import { asyncHandler, type Handler } from '../../http/types';
import { requireUuidActor } from '../../http/validation';
import type { SearchService } from './search.service';
import { parseSearchCasesQuery, validateSearchSimilar } from './search.validation';

export function createSearchHandlers(service: SearchService) {
  const searchSimilar: Handler = asyncHandler(async (req, res) => {
    const auth = requireUuidActor(req);
    const input = validateSearchSimilar(req.body);
    const result = await service.searchSimilar(auth, input);
    res.status(200).json(result);
  });

  const searchCases: Handler = asyncHandler(async (req, res) => {
    const auth = requireUuidActor(req);
    const query = parseSearchCasesQuery(req.query);
    const result = await service.searchCases(auth, query);
    res.status(200).json(result);
  });

  return { searchSimilar, searchCases };
}
