**Day 2:**  
Collaboration:  
When one component of the application interacts with another then that process is known as collaboration. It brings 2 benefits:

1. Modularity  
2. Reusability

In order to implement collaboration, servlet API provides an interface known as *RequestDispatcher*. It provides 2 methods:

1. *forward()*  
2. *include()*

In case of *forward()*, control jumps to the target resource and that resource generates a response back to the client.  
In case of *include()*, control jumps to the target resource, takes the response of target, comes back to the source resource and the source resource generates a response back to the client.

A reference of type *RequestDispatcher* can be obtained using *getRequestDispather()* method of *ServletRequest* interface.

Session Management:  
When client connects to server, there is a logical contract established between client and server known as Session. During this session, client may make multiple requests towards server and server has to maintain client specific state across all the requests. This process is known as Session Management.

In any web application, client performs transactions by making multiple requests towards server. Server has to maintain client specific state across all the requests which is not possible by default because HTTP is a stateless protocol. This problem is resolved using Session Management.

There are 4 techniques available for session management:

1. URL Encoding  
2. Hidden Form Fields  
3. Cookies  
4. Servlet API – *HttpSession*

URL Encoding:  
In this approach, every URL is encoded with some special characters. This can be achieved using several options e.g. *encodeURL()* method of *HttpServletResponse* interface.

Hidden Form Fields:  
In this approach, state is maintained using HIDDEN form field.   
E.g. *\<input type \= “hidden” …/\>*

Cookies:  
Cookie is a simple text data created on server but stored on client side. It can be used to store client-specific information.

Servlet API – *HttpSession*:  
It is an interface meant for holding client specific information. It provides several methods out of which 2 are frequently used:

1. *setAttribute()*  
2. *getAttribute()*

The reference of type *HttpSession* is obtained using *getSession()* method of *HttpServletRequest* interface.

There are 2 forms:

1. *getSession()*  
2. *getSession(boolean)*

The first form returns the existing session if available otherwise creates a new one and returns the same.

The second form with value *true* works same as that of the first. The value *false* does not create a new session, it returns *null*.

Working of HttpSession:  
When *getSession()* method is invoked, it checks whether there is any cookie coming from client along with HTTP request or not. If it does not find any cookie, it understands that the client does not have any session associated. In this case, web container creates a new session. For every newly created session, container assigns a unique identity known as Session ID. Further, container stores the session ID and the corresponding session in a Map based collection. Then it generates a cookie with the session ID and sends it back to the client via HTTP response. When the client makes sub-sequent requests, sends the cookie back to server and server understands that the client already has session associated and hence does not create new session.

*HttpSession* interface provides several other utility methods:

1. *isNew()*  
2. *getId()*  
3. *setMaxInactiveInterval()*  
4. *invalidate()*

Resources in Web Application:  
A web application is composed of several types of resources like:

1. HTML Files  
2. JSP Files  
3. Servlets  
4. Image Files  
5. Media Files  
6. Other Documents like PDFs

When it is about application deployment, it must be done in the form of single file. Since it is a web application, the file is referred as WAR file where WAR stands for Web Archive.

Other Resources in Web Application:  
Apart from regular types of resources, there are several other types of resources present in a web application. These resources are handled using several predefined interfaces:

1. *HttpServletRequest*  
2. *HttpServletResponse*  
3. *HttpSession*  
4. *ServletConfig*  
5. *ServletContext*

*HttpServletRequest*:  
Used to perform any operation when client makes a request to server. E.g. Fetching request parameters.

*HttpServletResponse*:  
Used to perform any operation when server sends a response back to client.  
E.g. Encoding the URL, Redirecting to some different resource etc.

*HttpSession*:  
Used to handle client specific information. Its object is created for every new client. A client can make multiple requests within a single session. Therefore, data bound to session survives across multiple requests.

*ServletConfig*:  
It is responsible for holding configuration specific information about the servlet. Web container creates an object of type *ServletConfig* for every servlet. It can also be used to fetch initialization parameters if any configured for the servlet. It is done using *getInitParameter()* method.

*ServletContext*:  
It is responsible for holding application specific information. Web container creates an object of type *ServletContext* for every web application. It provides relevant methods for handling application specific information e.g. *setAttribute()*.

Introduction to Filters and Listeners:  
Apart from regular managed web components like Servlet and JSP, there are 2 special server side managed components: Filters and Listeners

Filter:  
Filter is a server side component used for intercepting web requests. It can be used to perform any pre-processing or post-processing operation.

When a client makes a request towards servlet, a filter can come in between and intercept that request. Filter brings pluggable approach in the workflow. It can be added or removed without modifying the existing code.

Implementing Filters:  
Filters are implemented using a Java class that has to make use of filter API. It mainly provides following:

1. *Filter (Interface)*  
2. *FilterChain (Interface)*  
3. *HttpFilter (Class)*

Listener:  
Listener is a server side component used for listening to the events occurred in a web application and taking necessary actions against them.  
These events are resource-oriented events like:

1. Application is loaded  
2. Application is unloaded  
3. Session is created  
4. Session is destroyed

Implementing Listeners:  
Listeners are implemented using a Java class that has to implement corresponding listener specific interface.  
E.g:

* *ServletContextListener*   
* *HttpSessionListener*

JSP:  
JSP stands for Jakarta Server Pages. It is a web component used to extend the functionality of web server. It can be used to generate dynamic web contents.

Why JSP:  
In any web application development, there are mainly 2 roles involved:

1. Web Developer  
2. Web Designer

Web Developers come from development background whereas web designers come from designing background. When the degree of presentation logic is higher than processing logic, it becomes difficult for web designer to handle the same using servlet as servlets are written using a Java class. To address this problem, Jakarta specification provides one more web component i.e. JSP.  
It allows web designers to design dynamic web pages without writing a Java code. It also allows to acquire Java features without writing a Java code.

Life Cycle of JSP:  
The life cycle of JSP consists of 3 stages:

1. Instantiation and Initialization  
2. Service  
3. Destroy

There are 3 life cycle methods available:

1. *jspInit()*  
2. *\_jspService()*  
3. *jspDestroy()*

When JSP is requested for very first time, it is loaded by web container. Once loading is finished, container compiles it and converts it into servlet. The Java class required for this servlet is also generated by web container. Therefore, JSP is a wrapper (abstraction) on the top of servlet. Further, container instantiates this servlet and invokes *jspInit()* method. Then it invokes *\_jspService()* method.

Container invokes ­*\_jspService()* for every request.

When the server is stopped or application is undeployed, it invokes *jspDestroy()* method.

JSP File Structure:  
A JSP file can contain following:

1. HTML Tags  
2. Any valid Java code  
3. JSP Tags

JSP Tags:  
JSP tags are divided into 3 categories:

1. Directives  
2. Scripting Elements  
3. Standard Actions

Directives:  
Directives are denoted using *\<%@ … %\>* delimiters.  
They are of 3 types:

1. *page*  
2. *include*  
3. *taglib*

*page*:  
It is used to configure JSP page. It provides several attributes:

* *session*  
* *import*  
* *isThreadSafe*  
* *errorPage*  
* *isErrorPage*

*session*:  
Accepts the value either *true* or *false*. It defaults to *true*. The value *true* indicates that the page participates in a session. It also makes an implicit object called as *session* available. The value *false* indicates that the page does not participate in the session and due to this the implicit object *session* is not available.

*import*:  
Allows to import public declarations from packages other than *java.lang*.

*isThreadSafe*:  
Accepts the value either *true* or *false*. It defaults to *true*. This is in contrast to thread-safety concept of multithreading. In case of *true*, container allows multiple clients to access the JSP at same time.

*errorPage*:  
Allow to divert the control to another JSP page if the current JSP contains a Java code that fires an exception. 

*isErrorPage*:  
Accepts the value either *true* or *false*. It defaults to *false*. A JSP can be configured as an error-page using the value *true*. It also makes an implicit object called as *exception* available.

*include*:  
Allows to include resources like HTML, JSP or even text files in the page. It is done using a *file* attribute.

*taglib*:  
It is used to locate external tag libraries while working with user defined tags (custom tags).
