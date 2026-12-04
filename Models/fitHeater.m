function [parameters, rmse] = fitHeater()
% Identify a delayed first-order heater from the 0-to-80% Lab 7 step.
folder = fileparts(mfilename('fullpath'));
d = load(fullfile(folder,'Data','act700.mat'),'timeAct','tempAct','dutyAct');
t = double(d.timeAct(:)); observed = double(d.tempAct(:));
duty = double(d.dutyAct(:))/100;
stepIndex = find(abs(duty-duty(1)) > .01,1);
assert(~isempty(stepIndex),'The file has no duty-cycle step.');
stepTime = t(stepIndex);
stepAmplitude = duty(stepIndex)-duty(1);
ambient = observed(1);
predict = @(p) ambient + stepAmplitude*p(1)*(1-exp(-max(0,t-stepTime-p(3))/p(2)));
values = exp(fminsearch(@(p) mean((predict(exp(p))-observed).^2),log([80 145 16.75])));
rmse = sqrt(mean((predict(values)-observed).^2));
parameters = struct('ambientC',ambient,'gainCPerDutyFraction',values(1), ...
    'timeConstantS',values(2),'delayS',values(3),'measuredStepS',stepTime);
end
