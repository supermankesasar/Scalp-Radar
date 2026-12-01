/* Deterministic f64 kernels, same initialization as scan_math.mjs. No system imports. */
#define CAP 4096
static double input[CAP*3], output[CAP];
__attribute__((export_name("input_ptr"))) double *input_ptr(void){return input;}
__attribute__((export_name("output_ptr"))) double *output_ptr(void){return output;}
__attribute__((export_name("capacity"))) int capacity(void){return CAP;}
static double max(double a,double b){return a>b?a:b;}
static double absd(double x){return __builtin_fabs(x);}
__attribute__((export_name("ema"))) void ema(int n,int p){
 double avg=0;for(int i=0;i<p;i++)avg+=input[i];avg/=p;output[p-1]=avg;
 double alpha=2.0/(p+1);for(int i=p;i<n;i++){avg=input[i]*alpha+avg*(1-alpha);output[i]=avg;}
}
__attribute__((export_name("rsi"))) double rsi(int n,int p){
 double gain=0,loss=0;for(int i=1;i<=p;i++){double d=input[i]-input[i-1];gain+=max(d,0);loss+=max(-d,0);}gain/=p;loss/=p;
 for(int i=p+1;i<n;i++){double d=input[i]-input[i-1];gain=(gain*(p-1)+max(d,0))/p;loss=(loss*(p-1)+max(-d,0))/p;}return loss==0?(gain>0?100:50):100-100/(1+gain/loss);
}
__attribute__((export_name("atr"))) double atr(int n,int p){
 double avg=0;for(int i=1;i<n;i++){double hi=input[3*i],lo=input[3*i+1],prev=input[3*(i-1)+2];double tr=max(hi-lo,max(absd(hi-prev),absd(lo-prev)));if(i<=p){avg+=tr;if(i==p)avg/=p;}else avg=((p-1)*avg+tr)/p;}return avg;
}
