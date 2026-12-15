% Free-space, center-fed PEC strip dipole. Run in a fresh working directory.
pkg load csxcad;
pkg load openems;
args = argv();
tip = str2double(args{1});       % half of overall length in mm
step = str2double(args{2});      % maximum free-space cell in mm
extent = str2double(args{3});    % half of computational box in mm
f0 = 299792458 / (4 * tip * 1e-3);
fdtd = InitFDTD('NrTS', 12000, 'EndCriteria', 1e-5);
fdtd = SetGaussExcite(fdtd, f0, 0.5*f0);
fdtd = SetBoundaryCond(fdtd, repmat({'PML_8'}, 1, 6));

csx = InitCSX();
mesh.x = SmoothMeshLines([-extent -1 1 extent], step, 1.35);
mesh.y = SmoothMeshLines([-extent 0 extent], step, 1.35);
mesh.z = SmoothMeshLines([-extent -tip -1 1 tip extent], step, 1.35);
csx = DefineRectGrid(csx, 1e-3, mesh);
csx = AddMetal(csx, 'strip');
csx = AddBox(csx, 'strip', 10, [-1 0 -tip], [1 0 -1]);
csx = AddBox(csx, 'strip', 10, [-1 0 1], [1 0 tip]);
[csx, port] = AddLumpedPort(csx, 5, 1, 50, [-1 0 -1], [1 0 1], [0 0 1], true);
far_hz = str2double(args{4});
if far_hz > 0
  lo = [mesh.x(11) mesh.y(11) mesh.z(11)];
  hi = [mesh.x(end-10) mesh.y(end-10) mesh.z(end-10)];
  if any(lo >= [-1 0 -tip]) || any(hi <= [1 0 tip])
    error('Increase box half-width to enclose the strip inside the near-field surface');
  endif
  [csx, box] = CreateNF2FFBox(csx, 'field', lo, hi, 'Frequency', far_hz);
endif
WriteOpenEMS('model.xml', fdtd, csx);
status = system('openEMS model.xml --numThreads=2');
if status != 0
  error('openEMS solver failed');
endif
freq = linspace(0.65*f0, 1.25*f0, 241);
port = calcPort(port, '.', freq, 'RefImpedance', 50);
gamma = port.uf.ref ./ port.uf.inc;
if any(!isfinite(gamma))
  error('Invalid reflection coefficient');
endif
fid = fopen('dipole.s1p', 'w');
fprintf(fid, '! PEC strip dipole, length %g mm, gap 2 mm, width 2 mm, max cell %g mm, box half-width %g mm\n', 2*tip, step, extent);
fprintf(fid, '# Hz S RI R 50\n');
fprintf(fid, '%.12g %.12g %.12g\n', [freq(:), real(gamma(:)), imag(gamma(:))].');
fclose(fid);

if far_hz > 0
  theta = 0:5:180;
  phi = 0:5:355;
  far = CalcNF2FF(box, '.', far_hz, theta*pi/180, phi*pi/180, 'Mode', 1);
  tone = calcPort(port, '.', far_hz, 'RefImpedance', 50);
  power = [tone.P_inc tone.P_acc far.Prad far.Dmax];
  if any(!isfinite(power)) || any(power <= 0)
    error('Invalid incident, accepted or radiated power or peak directivity');
  endif
  fid = fopen('power.dat', 'w');
  fprintf(fid, '%.15g %.15g %.15g %.15g\n', power);
  fclose(fid);
  [T, P] = ndgrid(theta, phi);
  D = 4*pi * far.P_rad{1} / far.Prad;
  assert(isequal(size(D), size(T)));
  fid = fopen('pattern.csv', 'w');
  fprintf(fid, 'theta_deg,phi_deg,directivity_linear\n');
  fprintf(fid, '%g,%g,%.12g\n', [T(:), P(:), D(:)].');
  fclose(fid);
endif
