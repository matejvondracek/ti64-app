function [rid, res] = reconstruct(id, par)
% RECONSTRUCT  Prior-beta reconstruction of a stored LOADED map, ported from EBSD_part2.m
%   (Research Assignment, MTEX 6.1; docs/beta_reconstruction_method.md) to MTEX 7.2.
%   [rid, res] = ti64.reconstruct(id, par)
%   par fields (degrees, same names as python ReconParams): cleanAngle, noiseMaxIndexed, noiseMaxVoid,
%   segAngle, smoothIter, method ('variantGraph'|'graph'), vgThreshold, vgTolerance, vgNumIter,
%   vgInflation, graphThreshold, graphTolerance, graphInflation, minProb, orRefine (true/false),
%   orChoice ('burgers' (default) | 'refined' with orQuat = the OR of 'Check OR refinement' (ti64.checkOR),
%   a b c d parent -> child | 'legacy' = steps recorded before fix 6.8.8: orRefine, orMaxDev (refined OR kept if
%   <= this from Burgers), orMode ('limit'|'burgers'|'refined')),
%   mergeMode ('single'|'progressive'), mergeThreshold, mergeStart, mergeStep, inclusionMaxSize,
%   badFit, histMinECD, stepAngle, noiseAngle, sweep (n x 2 cell {mode, deg}), logFile ('' = none),
%   minParentECD (um, 0 = off), minParentPx (px, 0 = off) + minParentHost ('boundary' | 'orientation'),
%   minChildECD / minChildPx / minChildHost (the same for untransformed alpha grains): see mergeSmall.
%   Stores struct(ebsd = PARENT MAP, job, parentGrains, parentEBSD, ebsdKept, childGrains, ebsdRaw, gBpre,
%   misPre) under rid. The parent map is the loaded map with the parent EBSD on the kept pixels (removed
%   noise filled from its parent grain, state 5, fix 6.8.2) and props ti64_parent_grain, ti64_recon_fit (deg), ti64_recon_state (codes as
%   RECON_* in python/ti64app/backends/base.py). res: summary numbers.
%   MTEX 7 changes vs EBSD_part2.m: noise grains with 'alpha', 0 (MTEX 7 calcGrains would otherwise
%   swallow small voids, decisions D7); [grains, ebsd] = calcGrains syntax; how2plot read-only.

tAll = tic;
ebsdRaw = ti64.store('get', id);
deg = degree;
% noise cleanup, alpha grains, job with ideal Burgers (shared with ti64.checkOR, fix 6.8.8)
[ebsdRaw, ebsd, grains, job, p2cB, keep, r0] = ti64.childJob(ebsdRaw, par);
res.beta_added = r0.beta_added; res.n_noise_px = r0.n_noise_px; res.n_child_grains = r0.n_child_grains;
res = chooseOR(job, p2cB, par, res);

% --- reconstruction ---
switch par.method
  case 'variantGraph'
    job.calcVariantGraph('threshold', par.vgThreshold * deg, 'tolerance', par.vgTolerance * deg);
    job.clusterVariantGraph('numIter', par.vgNumIter, 'inflationPower', par.vgInflation);
    job.calcParentFromVote('minProb', par.minProb);
  case 'graph'
    job.calcGraph('threshold', par.graphThreshold * deg, 'tolerance', par.graphTolerance * deg);
    job.clusterGraph('inflationPower', par.graphInflation);
    job.calcParentFromGraph;
    job.calcGBVotes('p2c', 'threshold', par.graphThreshold * deg, 'tolerance', par.graphTolerance * deg);
    job.calcParentFromVote('minProb', par.minProb);
end
grainsPre = job.grains; mergeIdPre = job.mergeId;

% --- neighbour misorientation before merging ---
gPre = grainsPre(grainsPre.phaseId == job.parentPhaseId);
gBpre = gPre.boundary(job.csParent.mineral, job.csParent.mineral);
pairInd = gPre.id2ind(gBpre.grainId);
moPre = gPre.meanOrientation;
misPre = angle(moPre(pairInd(:, 1)), moPre(pairInd(:, 2))) / deg;
segLen = gBpre.segLength;
pairFull = grainsPre.id2ind(gBpre.grainId);

% --- merge sweep (numbers only) ---
if isfield(par, 'sweepModes') && isempty(par.sweepModes)
  sw = cell(0, 2);
elseif isfield(par, 'sweepModes')             % from Python: modes (cell) + thresholds (vector)
  sw = [cellstr(par.sweepModes(:)), num2cell(double(par.sweepThr(:)))];
else
  sw = par.sweep;
end
res.sweep = zeros(size(sw, 1), 4);
for k = 1:size(sw, 1)
  job.grains = grainsPre; job.mergeId = mergeIdPre;
  doMerge(job, par, sw{k, 1}, sw{k, 2} * deg);
  job.mergeInclusions('maxSize', par.inclusionMaxSize);
  res.sweep(k, :) = mergeMetrics(job, par, mergeIdPre, pairFull, misPre, segLen);
end

% --- chosen merge ---
job.grains = grainsPre; job.mergeId = mergeIdPre;
doMerge(job, par, par.mergeMode, par.mergeThreshold * deg);
job.mergeInclusions('maxSize', par.inclusionMaxSize);
res.reconsider = isfield(par, 'reconsider') && logical(par.reconsider);
if res.reconsider, res = reconsiderRound(job, par, res); end
res = mergeSmall(job, par, res, true);
res = mergeSmall(job, par, res, false);
fin = mergeMetrics(job, par, mergeIdPre, pairFull, misPre, segLen);

% --- results ---
pg = job.parentGrains;
pe = job.calcParentEBSD;
fitDeg = pe.fit / deg; hasFit = ~isnan(fitDeg);
A = area(pg); E = 2 * sqrt(A / pi);
childArea = area(job.grainsPrior);
isChild0 = job.grainsPrior.phaseId == job.childPhaseId;
res.n_grains_min_ecd = nnz(E >= par.histMinECD);
res.n_grains_all = numel(E);
res.rec_frac = sum(childArea(job.isTransformed)) / sum(childArea(isChild0));
res.mean_fit_deg = mean(fitDeg(hasFit));
res.bad_fit_frac = mean(fitDeg(hasFit) > par.badFit);
res.ecd_aw_um = sum(E .* A) / sum(A);
res.bridged_pct = fin(3); res.split_pct = fin(4);
misClasses = [0 0.5 1 1.5 2 2.5 3 4 5 7.5 10 15 inf];
res.mis_share = accumarray(discretize(misPre, misClasses), segLen, [numel(misClasses) - 1 1]) / sum(segLen);
res.fit_quantiles = quantile(fitDeg(hasFit), [0.1 0.25 0.5 0.75 0.9]);
res.minutes = toc(tAll) / 60;

pmap = parentMap(ebsdRaw, keep, pe);
rid = ti64.store('put', struct('ebsd', pmap, 'job', job, 'parentGrains', pg, 'parentEBSD', pe, ...
  'ebsdKept', ebsd, 'childGrains', grains, 'ebsdRaw', ebsdRaw, 'gBpre', gBpre, 'misPre', misPre));

if isfield(par, 'logFile') && strlength(string(par.logFile)) > 0
  fid = fopen(par.logFile, 'a');
  fprintf(fid, ['%s | %s seg %.1f vgThr %.1f vgTol %.1f iter %d infl %.2f | gThr %.1f gTol %.1f gInfl %.2f | ' ...
    'minP %.2f merge %s %.1f incl %d | grains>=%gum %d recFrac %.1f%% meanFit %.2f badFit %.1f%% ' ...
    'ECDaw %.1f | %.1f min\n'], char(datetime('now', 'Format', 'yyyy-MM-dd HH:mm')), par.method, ...
    par.segAngle, par.vgThreshold, par.vgTolerance, par.vgNumIter, par.vgInflation, par.graphThreshold, ...
    par.graphTolerance, par.graphInflation, par.minProb, par.mergeMode, par.mergeThreshold, ...
    par.inclusionMaxSize, par.histMinECD, res.n_grains_min_ecd, 100 * res.rec_frac, res.mean_fit_deg, ...
    100 * res.bad_fit_frac, res.ecd_aw_um, res.minutes);
  fclose(fid);
end
end

function doMerge(job, par, mode, thr)
if thr <= 0, return; end
if strcmp(mode, 'progressive')
  steps = unique([par.mergeStart * degree:par.mergeStep * degree:thr, thr]);
  steps = steps(steps <= thr);
else
  steps = thr;
end
for st = steps, job.mergeSimilar('threshold', st); end
end

function res = mergeSmall(job, par, res, child)
% Minimum grain size (2026-12-08/09; same steps as pymtex_recon.merge_small_parents / small_parent_pairs).
% child = false: parent grains with an ECD below par.minParentECD (um) or fewer pixels than par.minParentPx (0 = off)
% are merged into a parent neighbour and take its parent orientation (so the merged grain keeps the host's orientation;
% calcParentEBSD then picks each alpha point's closest variant). Host: a neighbour that is not small itself first, then
% par.minParentHost 'boundary' = the longest shared boundary or 'orientation' = the closest mean parent orientation
% (ties: the longer boundary); chains of small grains end at one host (a cycle: its largest). At most 5 rounds.
% child = true: the same (up to 20 rounds, so chains of small alpha grains reach a beta neighbour) for the untransformed alpha grains (minChildECD / minChildPx / minChildHost);
% 'orientation' = the parent neighbour with a Burgers variant closest to the alpha mean orientation; the alpha grain
% becomes part of that parent grain.
if child, who = 'Child'; pre = 'child'; nr = 20; else, who = 'Parent'; pre = 'small'; nr = 5; end
minECD = 0; if isfield(par, ['min' who 'ECD']), minECD = double(par.(['min' who 'ECD'])); end
minPx = 0; if isfield(par, ['min' who 'Px']), minPx = double(par.(['min' who 'Px'])); end
host = 'boundary'; if isfield(par, ['min' who 'Host']), host = char(par.(['min' who 'Host'])); end
lw = lower(who);
res.(['min_' lw '_ecd_um']) = minECD; res.(['min_' lw '_px']) = minPx;
res.([pre '_merged_grains']) = 0; res.([pre '_merged_area_um2']) = 0;
if minECD <= 0 && minPx <= 0, return; end
res.(['min_' lw '_host']) = host;
for rnd = 1:nr
  g = job.grains;
  A = area(g); E = 2 * sqrt(A / pi); npx = g.grainSize;
  isP = g.phaseId(:) == job.parentPhaseId;
  if child, isS = g.phaseId(:) == job.childPhaseId; else, isS = isP; end
  lim = false(size(isP));
  if minECD > 0, lim = lim | E(:) < minECD; end
  if minPx > 0, lim = lim | npx(:) < minPx; end
  small = isS & lim;
  if ~any(small), break; end
  gB = g.boundary;
  ids = gB.grainId; L = gB.segLength;
  ok = all(ids > 0, 2) & ids(:, 1) ~= ids(:, 2);
  if ~any(ok), break; end
  [u, ~, k] = unique(sort(ids(ok, :), 2), 'rows');
  Lu = accumarray(k, L(ok));
  ind = reshape(g.id2ind(u), [], 2);
  S = [ind(:, 1); ind(:, 2)]; H = [ind(:, 2); ind(:, 1)]; LL = [Lu; Lu];
  keep = small(S) & isP(H);
  S = S(keep); H = H(keep); LL = LL(keep);
  if isempty(S), break; end
  m = zeros(size(S));
  if strcmp(host, 'orientation')
    posP = zeros(numel(isP), 1); posP(isP) = 1:nnz(isP);
    mo = g(isP).meanOrientation;
    if child
      posC = zeros(numel(isS), 1); posC(isS) = 1:nnz(isS);
      mc = g(isS).meanOrientation;
      V = variants(job.p2c, mo(posP(H)));                 % the alpha variants of every host: n x nV
      c = mc(posC(S));
      m = min(angle(repmat(c(:), 1, size(V, 2)), V), [], 2) / degree;
    else
      m = angle(mo(posP(S)), mo(posP(H))) / degree;
    end
  end
  srt = sortrows([S, double(small(H)), m(:), -LL(:), H]);
  [Su, first] = unique(srt(:, 1), 'first');
  hostOf = zeros(numel(isP), 1); hostOf(Su) = srt(first, 5);
  sInd = []; rInd = [];
  for s = Su(:)'
    seen = s; r = hostOf(s);
    while hostOf(r) > 0 && ~any(seen == r)
      seen(end + 1) = r; %#ok<AGROW>
      r = hostOf(r);
    end
    if any(seen == r)                                % a cycle of small grains: its largest
      cyc = seen(find(seen == r, 1):end);
      [~, kmax] = max(A(cyc)); r = cyc(kmax);
    end
    if r ~= s, sInd(end + 1) = s; rInd(end + 1) = r; end %#ok<AGROW>
  end
  if isempty(sInd), break; end
  g.prop.meanRotation(sInd) = g.prop.meanRotation(rInd);   % the host's orientation: the merge keeps it
  if child, g.phaseId(sInd) = job.parentPhaseId; end      % the alpha grain becomes part of the parent grain
  n = double(max(g.id));
  M = sparse(double(g.id(sInd)), double(g.id(rInd)), 1, n, n);
  [gm, parentId] = merge(g, M + M');
  job.grains = gm;
  job.mergeId = parentId(job.mergeId);
  res.([pre '_merged_grains']) = res.([pre '_merged_grains']) + numel(sInd);
  res.([pre '_merged_area_um2']) = res.([pre '_merged_area_um2']) + sum(A(sInd));
end
if child        % fix 6.8.9 item 3: what is left and why (below the limit = no beta neighbour to join)
  g = job.grains;
  c = g.phaseId(:) == job.childPhaseId;
  A = area(g); lim = false(size(c));
  if minECD > 0, lim = lim | 2 * sqrt(A(:) / pi) < minECD; end
  if minPx > 0, lim = lim | g.grainSize(:) < minPx; end
  res.child_left_small = nnz(c & lim); res.child_left_large = nnz(c & ~lim);
end
end

function res = reconsiderRound(job, par, res)
% Second voting round (fix 6.8.2 item 2, same steps as pymtex_recon._reconsider): the child grains left untransformed
% vote with their boundaries to the parent grains already reconstructed (calcGBVotes 'p2c', MTEX 7.2 doc
% GrainGraphBasedReconstruction / TriplePointBasedReconstruction), take the parent where the fit is within the
% threshold, then merge similar parents and inclusions again.
npx = job.grainsPrior.numPixel;
before = job.isTransformed;
res.reconsider_child_grains_before = numel(job.childGrains);
job.calcGBVotes('p2c', 'threshold', par.reconsiderThreshold * degree, 'tolerance', par.reconsiderTolerance * degree);
job.calcParentFromVote;
doMerge(job, par, par.mergeMode, par.mergeThreshold * degree);
job.mergeInclusions('maxSize', par.inclusionMaxSize);
after = job.isTransformed;
isNew = after & ~before;
res.reconsider_grains = nnz(isNew);
res.reconsider_px = sum(npx(isNew));
res.reconsider_lost_grains = nnz(before & ~after);
res.reconsider_child_grains_after = numel(job.childGrains);
end

function m = mergeMetrics(job, par, mergeIdPre, pairFull, misPre, segLen)
% [grains >= histMinECD, area-weighted ECD (um), bridged steps (%), split noise (%)]
pg = job.parentGrains; A = area(pg); E = 2 * sqrt(A / pi);
pre2final = zeros(max(mergeIdPre), 1);
pre2final(mergeIdPre) = job.mergeId;
inside = pre2final(pairFull(:, 1)) == pre2final(pairFull(:, 2));
isStep = misPre > par.stepAngle; isNoise = misPre < par.noiseAngle;
m = [nnz(E >= par.histMinECD), sum(E .* A) / sum(A), ...
     100 * sum(segLen(isStep & inside)) / sum(segLen(isStep)), ...
     100 * sum(segLen(isNoise & ~inside)) / sum(segLen(isNoise))];
end

function P = parentMap(ebsdRaw, keep, pe)
% loaded map with the parent EBSD put back on the kept pixels (same codes as pymtex_recon.parent_map)
P = ebsdRaw;
n = numel(P.phaseId);
ph0 = P.phaseId(:);
niId = P.name2id('notIndexed');
betaId = P.name2id('Ti (beta)');
real = ~isnan(P.prop.oldId(:));
removed = ~keep(:) & real & P.isIndexed(:);
P.phaseId(removed) = niId;
[tf, loc] = ismember(pe.id, P.id);
assert(all(tf), 'ti64:reconstruct:ids', 'parent EBSD pixels not found in the loaded map');
P.rotations(loc) = pe.rotations;
P.phaseId(loc) = pe.phaseId;
pgId = zeros(n, 1); pgId(loc) = pe.grainId;
fit = nan(n, 1); fit(loc) = pe.fit / degree;
ph = P.phaseId(:);
isChild = P.isIndexed(:) & ph0 ~= betaId & ph0 ~= niId & ~removed & real;
st = zeros(n, 1);                                         % 0 not indexed
st(removed) = 1;                                          % removed noise
st(isChild & ph == betaId) = 2;                           % reconstructed alpha
st(isChild & ph ~= betaId & ph ~= niId) = 3;              % untransformed alpha
st(ph0 == betaId & ~removed & real) = 4;                  % retained beta
P.phaseId(st == 0 & real) = niId;    % MTEX 7 calcGrains marks voids inside grains as indexed (D7)
ph = P.phaseId(:);
fit(st ~= 2) = NaN;
pgId(ph ~= betaId) = 0;
% removed noise filled from the grain it lies in (fix 6.8.2 item 11): majority of the reconstructed neighbours,
% iterating inward (ti64.dilationFill = hexgrid.dilation_fill); state 5, those it cannot reach stay removed
toFill = st == 1;
if any(toFill)
  nbr = ti64.neighbourTable(P.x(:), P.y(:), real, isa(P, 'EBSDhex'));
  src = ti64.dilationFill(toFill, pgId, st == 2 & pgId > 0, nbr);
  done = find(toFill & src > 0);
  s = src(done);
  P.rotations(done) = P.rotations(s);
  P.phaseId(done) = betaId;
  pgId(done) = pgId(s);
  st(done) = 5;
end
P.prop.ti64_parent_grain = reshape(pgId, size(P));
P.prop.ti64_recon_fit = reshape(fit, size(P));
P.prop.ti64_recon_state = reshape(st, size(P));
end

function res = chooseOR(job, p2cB, par, res)
% The OR the reconstruction uses (fix 6.8.8 item 2, same as pymtex_recon._choose_or): 'burgers' = ideal Burgers,
% 'refined' = the checked OR par.orQuat (recorded in the step, so replay uses the same OR), 'legacy' = refined in
% the run and used by orMode / orMaxDev (steps recorded before the explicit choice existed).
choice = 'legacy';
if isfield(par, 'orChoice'), choice = char(par.orChoice); end
res.or_dev_deg = NaN; res.or_used = 'burgers';
switch choice
  case 'refined'
    q = double(par.orQuat(:));
    job.p2c = orientation(quaternion(q(1), q(2), q(3), q(4)), job.csParent, job.csChild);
    res.or_dev_deg = angle(job.p2c, p2cB) / degree;
    res.or_used = 'refined';
  case 'legacy'
    if par.orRefine
      job.calcParent2Child;
      res.or_dev_deg = angle(job.p2c, p2cB) / degree;
      useRefined = strcmp(par.orMode, 'refined') || (strcmp(par.orMode, 'limit') && res.or_dev_deg <= par.orMaxDev);
      if useRefined, res.or_used = 'refined'; else, job.p2c = p2cB; end
    end
  otherwise
    job.p2c = p2cB;
end
res.or_quat = [job.p2c.a job.p2c.b job.p2c.c job.p2c.d];
end
