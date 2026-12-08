function [ebsdRaw, ebsd, grains, job, p2cB, keep, res] = childJob(ebsdRaw, par)
% CHILDJOB  Noise cleanup, alpha grains and the parentGrainReconstructor with the ideal Burgers OR, shared by
%   ti64.reconstruct and ti64.checkOR (fix 6.8.8: the OR check refines on exactly the grains the reconstruction
%   uses). Same steps as pymtex_recon._child_job. res: beta_added, n_noise_px, n_child_grains.
%   [ebsdRaw, ebsd, grains, job, p2cB, keep, res] = ti64.childJob(ebsdRaw, par)
deg = degree;
res = struct();
% Raw APEX exports of alpha-only scans have no cubic phase (JU04_area3/4, JU06_*.ang): add the parent phase
% (m-3m, a from Settings = par.betaLattice, EBSD_part2.m: 3.32 A) to the phase list BEFORE the reconstructor
% is built (fix 6.7.1 item 1). Phases are named by symmetry at load time, so 'Ti (beta)' <=> cubic phase.
if isfield(par, 'betaLattice'), aBeta = double(par.betaLattice); else, aBeta = 3.32; end
res.beta_added = ~any(strcmpi(ebsdRaw.mineralList, 'Ti (beta)'));
if res.beta_added            % MTEX 7.2 phaseList: CSList is a phaseItem array, phaseMap the file's phase numbers
  ebsdRaw.CSList(end + 1) = crystalSymmetry('m-3m', [aBeta aBeta aBeta], 'mineral', 'Ti (beta)');
  ebsdRaw.phaseMap(end + 1) = max(ebsdRaw.phaseMap) + 1;
end

% --- noise cleanup (on ALL pixels so grains don't grow into voids) ---
[grains1, e1] = calcGrains(ebsdRaw, 'angle', par.cleanAngle * deg, 'alpha', 0);
gid1 = e1.grainId;
isNoise = (grains1.isIndexed & grains1.numPixel <= par.noiseMaxIndexed) | ...
          (~grains1.isIndexed & grains1.numPixel <= par.noiseMaxVoid);
keep = ~ismember(gid1, grains1.id(isNoise));
clear grains1 e1 gid1
ebsd = ebsdRaw(keep);
[grains, ebsd] = calcGrains(ebsd, 'angle', par.segAngle * deg);
if par.smoothIter > 0, grains = smooth(grains, par.smoothIter); end
res.n_noise_px = nnz(~keep);
res.n_child_grains = numel(grains);

% --- job with the ideal Burgers OR ---
alpha = ebsd('Ti (alpha)');
job = parentGrainReconstructor(ebsd, grains);
job.csParent = ebsdRaw.CSList(ebsdRaw.name2id('Ti (beta)'));   % of the file, or added above
job.csChild = alpha.CS;
p2cB = orientation.Burgers(job.csParent, job.csChild);
job.p2c = p2cB;
end
