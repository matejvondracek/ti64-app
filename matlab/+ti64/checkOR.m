function res = checkOR(id, par)
% CHECKOR  'Check OR refinement' (fix 6.8.8 item 1) on a stored LOADED map: the parent-to-child orientation
%   relationship refined with job.calcParent2Child (the refinement ti64.reconstruct used before) on the alpha grains
%   of the reconstruction's noise cleanup + calcGrains (ti64.childJob), its deviation from ideal Burgers, the refined
%   OR and the grain pairs it was fitted on. Same result fields as pymtex_recon.check_or:
%   res.dev_deg, refined_quat / burgers_quat (a b c d, parent -> child), n_pairs_c2c (neighbouring alpha/alpha
%   grains with a misorientation >= 5 deg, the pairs calcParent2Child fits), n_pairs_p2c (beta/alpha pairs, only
%   used when beta covers > 1 % of the map), refined_plane_xyz / refined_dir_xyz and burgers_plane_xyz /
%   burgers_dir_xyz (parent-frame vectors the OR maps onto (0001) and [2-1-10] alpha), seconds.
%   res = ti64.checkOR(id, par)
t0 = tic;
ebsdRaw = ti64.store('get', id);
[~, ~, ~, job, p2cB, ~, res] = ti64.childJob(ebsdRaw, par);
deg = degree;

% the grain pairs the refinement uses
cName = job.csChild.mineral; pName = job.csParent.mineral;
gC = job.grains(cName);
res.n_pairs_c2c = 0;
mori = [];
if numel(gC) > 1
  gB = gC.boundary(cName, cName);
  pr = unique(sort(gB.grainId, 2), 'rows');
  pr = pr(all(pr > 0, 2), :);
  if ~isempty(pr)
    ind = gC.id2ind(pr);
    mo = gC.meanOrientation;
    mori = inv(mo(ind(:, 1))) .* mo(ind(:, 2));
    mori = mori(angle(mori) >= 5 * deg);
    res.n_pairs_c2c = numel(mori);
  end
end
res.n_pairs_p2c = 0;
if nnz(job.ebsdPrior.phaseId == job.parentPhaseId) > 0.01 * length(job.ebsdPrior)
  gBp = job.grains.boundary(pName, cName);
  if ~isempty(gBp)
    prp = unique(sort(gBp.grainId, 2), 'rows');
    res.n_pairs_p2c = size(prp(all(prp > 0, 2), :), 1);
  end
end

job.calcParent2Child;
p2c = job.p2c;
res.dev_deg = angle(p2c, p2cB) / deg;
% fix 6.8.9 item 2: misfit of every alpha/alpha pair (>= 5 deg) to the nearest alpha/alpha misorientation the OR
% predicts (same numbers as pymtex_recon.check_or with mtex misfit), for Burgers and for the refined OR
if ~isempty(mori)
  w = orMisfit(mori, p2cB, job.csParent) / deg;
  res.misfit_median_burgers_deg = median(w); res.misfit_share2_burgers = mean(w < 2);
  w = orMisfit(mori, p2c, job.csParent) / deg;
  res.misfit_median_refined_deg = median(w); res.misfit_share2_refined = mean(w < 2);
end
res.refined_quat = [p2c.a p2c.b p2c.c p2c.d];
res.burgers_quat = [p2cB.a p2cB.b p2cB.c p2cB.d];
[res.refined_plane_xyz, res.refined_dir_xyz] = orVectors(p2c, job.csChild);
[res.burgers_plane_xyz, res.burgers_dir_xyz] = orVectors(p2cB, job.csChild);
res.seconds = toc(t0);
end

function w = orMisfit(mori, p2c, csParent)
% angle (rad) of every child-to-child misorientation to the nearest one the OR predicts: the child variants of one
% parent, c2c_k = inv(c_1) * c_k (k >= 2; every pair of variants is symmetrically equivalent to one of these)
c = variants(p2c, orientation.id(csParent));
c = c(:);
c2c = inv(c(1)) .* c(2:end);
w = inf(numel(mori), 1);
for k = 1:numel(c2c)
  w = min(w, angle(mori(:), c2c(k)));
end
end

function [pl, di] = orVectors(p2c, csChild)
% parent-frame vectors (cartesian; cubic: = hkl / uvw) the OR maps onto (0001) and [2-1-10] alpha
v = inv(p2c) * Miller(0, 0, 0, 1, csChild);
pl = v.xyz;
w = inv(p2c) * Miller(2, -1, -1, 0, csChild, 'uvw');
di = w.xyz;
end
