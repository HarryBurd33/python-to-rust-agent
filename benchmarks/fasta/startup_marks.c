#define _GNU_SOURCE
#include <errno.h>
#include <sched.h>
#include <stdio.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
struct mark { struct timespec wall; struct rusage usage; };
static struct mark marks[6];
static int next_mark=0,failed=0;
int startup_mark(int index) {
    if(failed || index!=next_mark || index<0 || index>=6){failed=1;return -1;}
    if(clock_gettime(CLOCK_MONOTONIC,&marks[index].wall) || getrusage(RUSAGE_SELF,&marks[index].usage)){failed=1;return -1;}
    ++next_mark;return 0;
}
int startup_emit(void) {
    if(failed || next_mark!=6)return -1;
    cpu_set_t mask;CPU_ZERO(&mask);
    if(sched_getaffinity(0,sizeof(mask),&mask))return -1;
    int count=CPU_COUNT(&mask),cpu=-1,current=sched_getcpu();
    for(int i=0;i<CPU_SETSIZE;++i)if(CPU_ISSET(i,&mask)){cpu=i;break;}
    if(count!=1 || current<0 || current!=cpu)return -1;
    char line[1999];
    int size=snprintf(line,sizeof(line),"{\"v\":1,\"pid\":%ld,\"n\":%d,\"c\":%d,\"a\":%d,\"m\":[",(long)getpid(),count,cpu,current);
    if(size<0 || size>=(int)sizeof(line))return -1;
    size_t used=(size_t)size;
    for(int i=0;i<6;++i){
        struct rusage *u=&marks[i].usage;
        unsigned long long wall=(unsigned long long)marks[i].wall.tv_sec*1000000000ULL+(unsigned long long)marks[i].wall.tv_nsec;
        int n=snprintf(line+used,sizeof(line)-used,"%s[%llu,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%ld]",i?",":"",wall,
            (long)u->ru_utime.tv_sec,(long)u->ru_utime.tv_usec,(long)u->ru_stime.tv_sec,(long)u->ru_stime.tv_usec,
            u->ru_minflt,u->ru_majflt,u->ru_inblock,u->ru_oublock,u->ru_nvcsw,u->ru_nivcsw);
        if(n<0 || (size_t)n>=sizeof(line)-used)return -1;
        used+=(size_t)n;
    }
    if(sizeof(line)-used<4)return -1;
    line[used++]=']';line[used++]='}';line[used++]='\n';
    size_t at=0;
    while(at<used){ssize_t n=write(1,line+at,used-at);if(n<0 && errno==EINTR)continue;if(n<=0)return -1;at+=(size_t)n;}
    return 0;
}
