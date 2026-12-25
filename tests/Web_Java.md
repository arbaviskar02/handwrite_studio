**Web Based Java**  
**Day 1:**  
Introduction to Jakarta EE:  
Jakarta EE i.e. Jakarta Enterprise Edition is a platform specification designed for building web based as well as enterprise level applications.

Any application that is accessed via web browser is a web based application. It can be of 2 types:

1. Internet (Available to all users)  
2. Intranet (Available to specific users)

What is Enterprise Application?  
Any application that requires enterprise services is referred as Enterprise Application.  
Enterprise services are higher-end services e.g.

1. Scalability  
2. Availability  
3. Persistency  
4. Transaction Management  
5. Concurrency  
6. Security  
7. Asynchronous Messaging  
8. Task Scheduling

Jakarta EE Architecture:  
Jakarta EE is completely based upon Component Driven Architecture. A component is an application level reusable piece of code. 

A component is of 2 types:

1. Unmanaged  
2. Managed

Unmanaged Component:  
When a component is to be instantiated explicitly using *new* keyword then that component is called as an Unmanaged Component. In general, Java SE i.e. Java Standard Edition platform consists of Unmanaged Components.

Managed Component:  
When a component gets instantiated implicitly i.e. without *new* keyword then that component is called as Managed Component. In general, Jakarta EE platform consists of Managed Components.

Types of Managed Components:  
There are 2 types of managed components:

1. Web Components  
2. Business Components

Web Components:  
When a component is responsible for accepting a web request and generating a web response then that component is called as a Web Component. There are 2 types of web components: Servlet and JSP.

Business Components:  
When a component is responsible for handling business logic or domain specific logic then that component is called as a Business Component.  
In Jakarta EE, it is implemented using either simple Java classes or EJBs i.e. Enterprise Java Beans.

How Jakarta EE components are managed?  
Jakarta EE components are managed by some runtime environment known as Container.   
Since there are 2 types of managed components, there are 2 types of containers:

1. Web Container  
2. EJB Container

Web Container is a runtime environment responsible for managing web components like Servlet and JSP whereas EJB container is a runtime environment responsible for managing business components like EJB.

How containers are made available:  
Containers are made available by 3rd party software known as servers. Since there are 2 types of containers, there are 2 types of servers:

1. Web Server  
2. Application Server

Web Server:  
It is 3rd party software that provides a runtime environment known as Web Container. There are different types of web servers available out of which the most commonly used is Tomcat by Apache Software Foundation.

Application Server:  
It is an extended form of web server. It not only provides web container but EJB container also. There are different types of application servers available:

1. WebLogic by Oracle Corporation  
2. WebSphere by IBM  
3. JBoss by RedHat  
4. GlassFish by Oracle Corporation

Jakarta EE as a Specification:  
Jakarta EE is a specification i.e. set of rules. It does not provide any implementation. It is provided by 3rd party software known as Web Server and Application Server.

Introduction to Servlet:  
Servlet is a web component used to extend the functionality of web server. It runs on server side and hence can be used to handle server side processing. It can be used to generate dynamic web contents.

Why Servlet:  
Even though there are other parallel technologies available, servlets got wide acceptance. Since they are written in Java, they inherit all the features of Java language like Platform Independent, Robust, Secured, Multithreaded etc.

Implementing Servlets:  
Servlets are implemented using a Java class that is referred as Servlet implementation class. This class has to depend upon some API known as Servlet API. It mainly provides following:

1. *Servlet* (Interface)  
2. *GenericServlet* (Abstract Class)  
3. *HttpServlet* (Abstract Class)

The 1st option is not much recommended as it enforces to implement all the methods of the interface. The 2nd option is used in order to make servlet protocol independent. The 3rd option is used specifically for handling HTTP request and HTTP response.

HTTP Basics:  
HTTP stands for Hyper Text Transfer Protocol. It is a commonly used protocol in web applications. It is a stateless protocol. It does not maintain any conversational state with the client. 

Servlet API:  
It is an API used for implementing servlets. It mainly provides 2 packages:

1. *jakarta.servlet*  
2. *jakarta.servlet.http*

At the core level it provides following:

1. *HttpServlet* (Abstract Class)  
2. *ServletRequest* (Interface)  
3. *ServletResponse* (Interface)  
4. *HttpServletRequest* (Interface)  
5. *HttpServletResponse* (Interface)

Web Deployment:  
The web application that has been developed needs to be hosted on the web server so that it can provide support for the application specific components. This phase is known as Deployment.

Life Cycle of Servlet:  
The life cycle of servlet consists of several stages:

1. Instantiation and Initialization  
2. Service  
3. Destroy

There are 3 relevant life cycle methods available and these methods are declared by *Servlet* interface.

1. *init()*  
2. *service()*  
3. *destroy()*

When a servlet is requested for the very first time, it is loaded by web container and further it is instantiated as well. After instantiation, container invokes *init()* method. It is meant for handling initialization if any. After *init()*, container invokes *service()* method. It is meant for handling the request and generating the response.

When a servlet is requested sub-sequent times (2nd time onwards), container invokes only *service()* method for handling that request.

When the web server is stopped or the application is undeployed, container decides to remove the instances from memory. At this moment, it invokes *destroy()* method.

*service()* and *doGet()*:  
When the servlet is requested, for every request, container invokes *service()* method. It is used for handling the request and generating the response. The super class *HttpServlet* already implements *service()* method. This method identifies type of incoming HTTP request. HTTP requests can be of several types like GET, POST, PUT, DELETE, PATCH, TRACE, HEAD, OPTIONS etc. Depending upon the type, it invokes the relevant *doXxx()* method e.g. in case of GET, it invokes *doGet()* method or in case of POST, it invokes *doPost()* method. These *doXxx()* methods are already defined in the super class i.e. *HttpServlet*. In order to customize the implementation, they need to be overridden.

Accessing Servlets:  
Once a servlet is created, it can be requested using various options:

1. From Browser’s address bar (HTTP GET)  
2. Using HTML Anchor tag (HTTP GET)  
3. Using HTML Form  
4. Using another Servlet  
5. Using JSP

HTML Form Processing:  
Sometimes, user (client) sends information towards server through some HTML form. In this case, server has to fetch that information, process it and generate the response. This technique is called as HTML form processing, e.g. User Registration, User Validation, Enquiry Form etc.

When client sends data towards server, it is stored in the object of type *HttpServletRequest*. This data is always sent in the form of \[name=value\] pairs. This data is commonly referred as request parameter. To fetch this data, *HttpServletRequest* interface provides a method: *String* *getParameter(String)*.

Working with HTTP POST:  
During form submission, if the type of HTTP request is GET, the entire data is appended to URL. This leads to security concerns especially while sending confidential data. This problem can be overcome by making HTTP POST request because, in POST, data is not appended to URL; rather it is sent along with body of the web page as a payload.

HTTP GET			Vs			HTTP POST

1. In case of GET, request parameters are appended to URL whereas in case of POST, they are sent as a payload.  
2. In case of GET, there is a limitation on data transfer i.e. 8 KB whereas in case of POST, there is no any limitation.  
3. In case of GET, there is a limitation on URL length i.e. 255 characters whereas in case of POST, there is no any limitation.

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

**Day 3:**  
Scripting Elements:  
There are 3 types of scripting elements:

1. Declaration  
2. Scriptlet  
3. Expression

Declaration:  
It is denoted by *\<%\!...%\>* delimiters. It is meant for defining variables and methods.

Scriptlet:  
It is denoted by *\<%...%\>* delimiters. It is meant for writing any valid Java code. The code written inside scriptlet gets processed in the *\_jspService()* method defined within the JSP specific servlet implementation class generated by web container. Hence variables defined within a scriptlet become local variables to that method and if they are defined within a declaration section, they become field variables. Since one method cannot be defined within another method, it is not possible to define methods within a scriptlet. It must be done using declaration section only.

Expression:  
It is denoted by *\<%=\[EXPR\]%\>* delimiters. It is used to fetch value of a variable and render the result using some expression on the browser. It is also possible to invoke methods using expression provided they return a value.

Implicit Objects:  
These are the objects made available by web container by default to page authors. Depending upon the requirement, page authors can use these objects directly. These objects are referred by their names which are case sensitive.

* *request*  
* *response*  
* *session*  
* *out*  
* *config*  
* *application*  
* *page*  
* *pageContext*  
* *exception*

*request*:  
It is of type *jakarta.servlet.http.HttpServletRequest*. It is used to retrieve request specific parameters.  
E.g.  
\<%  
String value \= request.getParameter(“param-name”);  
%\>

*response*:  
It is of type *jakarta.servlet.http.HttpServletResponse*. It is used to handle any operation relevant to HTTP response.  
E.g.  
\<%  
response.sendRedirect(“[https\://www\.google.com](https://www.google.com)”);  
%\>

*session*:  
It is of type *jakarta.servlet.http.HttpSession*. It is used to handle session level data.  
E.g.  
\<%  
	session.setAttribute(“name”, “Value”);  
%\>

*out*:  
It is of type *jakarta.servlet.jsp.JspWriter*. It is used to throw out data via HTTP response.  
E.g.  
\<%  
 out.println(“some data”);  
%\>

*config*:  
It is of type *jakarta.servlet.ServletConfig*. It holds configuration specific information about the servlet that is generated by web container for every JSP. It can be used to retrieve initialization parameters if any configured.  
E.g.  
\<%  
	String paramValue \= config.getInitParameter(“param-name”);  
%\>

*application*:  
It is of type *jakarta.servlet.ServletContext*. It is used for handling application specific information.  
E.g.  
\<%  
	Object attrValue \= application.getAttribute(“attr-name”);  
%\>

*page*:  
It is of type *java.lang.Object*. It refers to an object of servlet class generated by web container for the JSP. It is similar to *this* keyword in Java.

*pageContext*:  
It is of type *jakarta.servlet.jsp.PageContext*. It is a single object through which other objects can be obtained. It is especially used while working with custom tags i.e. user defined tags.

*exception*:  
It is of type *java.lang.Throwable*. It is used to hold error information about the exception. It is not available by default. It is to be made available using *\[isErrorPage \= “true”\]* setting for *page* directive.

Standard Actions:  
JSP provides several tags which are used for performing standard operations and hence they are called as standard actions. All standard actions follow a common format: *\<prefix:suffix\>* where *prefix* is always *jsp* and *suffix* is the actual tag name.

*\<jsp:useBean\>*:  
Allows to instantiate a Java bean. Any class having fields, no-argument constructor, getters and setters is considered as a Java bean.  
It provides mainly 4 attributes:

* *id*  
* *class*  
* *type*  
* *scope*

*id*:  
Specifies unique identity for the bean using which it can be referred further.

*class*:  
Specifies fully qualified name of the bean specific class.

*type:*  
Specifies fully qualified name of the super class or interface type.   
If omitted, it defaults to class name.

*scope*:  
Specifies durability of the bean. It is of 4 types:

* *page (Default)*: Bean survives for the page only  
* *request*: Bean survives until response is generated  
* *session*: Bean survives until session is over  
* *application*: Bean survives until application is stopped

*\<jsp:setProperty\>*:  
Allows to assign values to the properties of the bean. It results into invocation of setter methods.

*\<jsp:getProperty\>*:  
Allows to retrieve values from the properties of the bean. It results into invocation of getter methods.

Setting Property Values:  
In order to set values for bean properties, *\<jsp:setProperty\>* action is used. It provides several options for setting the values out of which the most commonly used is *\[property \= “\*”\]* which indicates all properties.  
When request parameters travel towards server, container tries to match their names with bean property names. Once the match is found, container tries to find setter methods in the bean class as per Java’s naming convention. Once found, it calls those methods. Container uses Java’s reflection semantics for handling these things. Whatever type conversion required is also done by container.

There are other options for setting property values.  
\[*property \= “prop-name”*\]:  
It allows to set value for individual properties. This option also needs names to match.  
                   
\[*property \= “prop-name” param \= “param-name”*\]:  
It allows to map request parameter name with bean property name.  
E.g. *property \= “age” param \= “txt\_age”*

\[*property \= “prop-name” value \= “prop-value”*\]:  
It allows to assign value directly. It can be either a hard-coded value or a value taken from expression.  
E.g. *property \= “age” value \= “35”*  
*property \= “age” value \= “\<%=myAge%\>”*  
In case of *\<jsp:getProperty*\], container uses the same mechanism i.e. reflection but it invokes getter methods.

*\<jsp:forward\>*:  
Allows to forward the request to next resource which can be either HTML, Servlet or even JSP. It provides *page* attribute for specifying URL of the target resource.  
E.g.  
*\<jsp:forward page \= “next.jsp”/\>*

*\<jsp:include\>*:  
Allows including the content or response of the resource into the existing JSP page. The current page generates response back to the client. It provides *page* attribute for inclusion.  
E.g.  
*\<jsp:include page \= “next.jsp”/\>*

In the above code, request is forwarded to *next.jsp*, response from *next.jsp* is included into current JSP and current JSP sends final response back to the client.

\<%@ include .. %\>	      Vs   	\<jsp:include\>:  
JSP specification provides *include* directive as well as *include* action for including resources. Even though both of them are including resources, they behave differently.

The *include* directive includes the resource at translation time whereas *include* action includes the resource at request time.

Since inclusion happens at translation time, *include* directive gives high performance whereas in case of *include* action, performance goes down because inclusion happens at every request.

However, in case of *include* directive, old state is reflected whereas in case of *include* action, latest state is reflected always.

Therefore, generally *include* directive is used while including static pages like HTML whereas *include* action is used while including dynamic pages like JSP.

*\<jsp:param\>*:  
It is used to send addition information either at the time of forwarding or including. Therefore, it must be used in conjunction with either *\<jsp:forward\>* or *\<jsp:include\>*.  
It provides 2 attributes: *name* and *value*.  
Custom Tags:  
JSP specification provides several tags like directives, scripting elements, standard actions etc. However, sometimes as per the domain requirements, it is necessary to create tags which are called as user defined tags or custom tags.

Limitations on *useBean, setProperty* and *getProperty*:  
Even though these actions are meant for bean instantiation and setting as well as getting values, they have limitations. They can work only upon Value Objects. If the requirement is beyond this limit, still it is to be done using scriptlets.

Custom tags can be used to reduce scriptlets in JSP and hence they are frequently used in web applications.

Creating Custom Tags:  
In order to create custom tags it is necessary to provide detailed instructions to web container about processing of the tag. This is done by using a Java class that is known as Tag Handler Class.

Once tag handler class is defined, it is to be mapped with the tag name so that when the tag is encountered in JSP, container refers to the corresponding class. This is done using a TLD file where TLD stands for Tag Library Descriptor. This file can have any name and extension but by convention, the extension is *.tld*.

That means for creating custom tags, 2 resources are required:

1. Tag Handler Class  
2. TLD File

Tag Handler Class:  
It is a class that provides instructions to container for processing the tag. In order to configure this class as a tag handler class, it has to depend upon some API known as “tagext” i.e. tag extension. It belongs to the package: *jakarta.servlet.jsp.tagext*. It mainly provides two things:

1. *Tag (Interface)*  
2. *TagSupport (Class)*

The tag handler class either can implement *Tag* interface or extend *TagSupport* class out of which class extension is a better option because it allows to override only those methods which are required. In general, there are 2 methods used frequently:

1. *doStartTag()*  
2. *doEndTag()*

*doStartTag()*:  
Web container invokes this method when it encounters starting of the tag. The method returns a value of type *int* which indicates how to proceed further e.g. whether to evaluate the body content or skip etc.

*doEndTag()*:  
Web container invokes this method when it encounters ending of the tag. The method returns a value of type *int* which indicates how to proceed further e.g. whether to evaluate the remaining page or skip page etc.

TLD File:  
TLD i.e. Tag Library Descriptor is a document or a file that specifies mapping between tag name and the corresponding tag handler class. It can have any name but by convention the extension is *.tld*. It can be placed anywhere but by convention, it has to be under */WEB-INF* folder. This file contains entries in XML format. 

Locating TLD File:  
The JSP page in which custom tag is to be used must specify location of the TLD file so that container can load entries from that TLD file and perform operations accordingly. It is done using *taglib* directive. It mainly provides 2 attributes:

1. *prefix*  
2. *uri* (Uniform Resource Identifier) \=\> Indicates path of TLD file.

**Day 4:**  
Introduction to Frameworks:  
In the context of Java programming model, technologies are mainly divided into 2 types:

1. Specification  
2. Framework

Specification:  
It is a set of rules. It does not provide any implementation. The actual implementation is provided by 3rd party software.  
E.g. HTML is a specification and it is implemented by 3rd party software known as Web Browser. Jakarta EE is a specification and it is implemented by 3rd party software known as web server or application server.

Framework:  
It is a partial implementation used to address common problems. It provides a basic foundation and further customizations can be done as per the requirement.

In case of Java based framework, since every source file gets compiled into *.class* file, the entire bunch of these *.class* files is shared in the form of *.jar* file where JAR means Java Archive. Therefore, to use any Java based framework, it is necessary to install required *.jar files* on the machine.

There are several Java based frameworks available and every framework has its own significance:

1. Struts : Used for developing web applications  
2. JSF : Used for developing web applications  
3. JUnit : Used for testing Java based applications  
4. Mockito : Used for creating mocks in test driven development  
5. EasyMock : Used for creating mocks in test driven development

Although there are several Java based frameworks available, 2 of them are very popular and frequently used:

1. Hibernate  
2. Spring

Introduction to Hibernate:  
Hibernate is a Java based framework meant for building persistence layer of an application. It is used to interact with database for handling persistence related operations which are commonly known as CRUD operations.

Why Hibernate?  
Prior to hibernate, there was only one option available for handling data persistency and it was JDBC. Although JDBC can be used for building persistence layer, it has several limitations.

* A lot of coding  
* SQL is mandatory  
* No support for object modeling, it requires further efforts  
* No support for performance optimization, it requires further efforts  
* No support for transaction management, it requires further efforts

These limitations can be overcome using Hibernate.

JDBC and Hibernate:  
Although Hibernate eliminates problems of JDBC, still is not considered as a replacement to JDBC because being a Java based framework, it internally uses JDBC for interacting with database. Therefore, it is an abstraction over JDBC.

Introduction to ORM:  
ORM stands for Object to Relational Mapping. It is a set of principles used to map domain specific objects to relational database tables. It involves mappings between class and table, fields and columns and hence objects and rows.

ORM Principles:

* Automated Persistence  
* Uses Metadata  
* Supports Object Modeling  
* Supports Performance Optimization  
* Supports Transaction Management  
* Provides Query Language

Automated Persistence:  
Allows to handle data persistency (CRUD) without SQL.

Uses Metadata:  
ORM handles data persistency without SQL however; it needs to understand about class-table mapping, database configuration setup etc. This is done by providing metadata which is of 2 types:

1. Mapping Metadata  
2. Configuration Metadata

Supports Object Modeling:  
In object-oriented programming, domain objects may have relationships e.g. HAS-A and IS-A. ORM provides support for mapping those types of relationships.

Supports Performance Optimization:  
ORM provides support for optimizing performance through several techniques like fetching strategies, caching etc.

Supports Transaction Management:  
ORM provides support for managing transactions ensuring atomicity (Execute ALL or NONE). 

Provides Query Language:  
ORM provides support to perform query operations using some query language that makes use of classes and their properties rather than tables and their columns.

Any framework that follows these ORM principles is known as ORM framework e.g. Hibernate, Toplink, Eclipselink, IBatis etc.

Hibernate Core API:  
Hibernate provides its core API through a base package known as *org.hibernate*. The core API mainly consists of:

* *Session*  
* *SessionFactory*  
* *Configuration*  
* *Transaction*  
* *Query*

*Session*:  
It is an interface from the base package. It is a light-weight object meant for handling data persistency. It wraps JDBC Connection.

*SessionFactory*:  
It is an interface from the base package. It is a heavy-weight object meant for obtaining a *Session*. It is recommended to have only one per application.

*Configuration*:  
It is a class from the package *org.hibernate.cfg*. It is used to configure hibernate based upon metadata. It is also used to obtain *SessionFactory*.

*Transaction*:  
It is an interface from the base package. It is used to manage transactions ensuring atomicity. It is mandatory while working with DML operations but not at the time of data retrieval.

*Query*:  
It is an interface from the package *org.hibernate.query*. It is used to perform query operations towards database.

Getting Started:

1. Setup Development Environment  
   1. JDK  
   2. IDE (Eclipse)  
   3. Relational DB (MySQL)  
   4. Hibernate Library JAR files  
        
2. Create an Entity Class  
   In the context of any ORM framework like Hibernate, the class of which an object is stored as a record into database table is referred as an entity class.  
     
3. Provide Mapping Metadata  
   Once the entity class is created, it needs to be mapped to relational database table. Its fields need to be mapped to the columns of the table. This is done using mapping metadata. It can be done using 2 options:  
* XML  
* Annotations  
  In case of XML, the file can have any name but by convention, it is \[Entity-Class\].hbm.xml. This file must be placed under *src/main/resources* folder.  
    
4. Provide Configuration Metadata  
   Even though hibernate eliminates the code for establishing connection with database, it is necessary to mention connection specific properties to hibernate. This is done using configuration metadata. It can be done using 2 options:  
* Declaratively  
* Programmatically  
  In case of declarative approach, it can be done either using PROPERTIES file or XML file where XML is preferred. In case of XML, by default, hibernate refers to the file known as *hibernate.cfg.xml*. This file must be placed under *src/main/resources* folder.  
5. Write a Main Class

Metadata without XML:  
In any ORM, metadata is of 2 types: Mapping and Configuration. It can be specified using an XML file however XML option has several drawbacks:

1. It is lengthy  
2. It is time-taking  
3. It is error-prone

This problem can be resolved by eliminating XML and in case of mapping metadata; annotations can be used whereas in case of configuration metadata, programmatic approach can be used.

Mapping Metadata using Annotations:  
In this approach, mappings are done using annotations. There are 2 types of annotations:

1. Hibernate Annotations  
2. JPA Annotations

Hibernate Annotations:  
These are the annotations provided by Hibernate itself. They can be used to handle mappings between class and table, field and column etc.

JPA Annotations:  
JPA stands for Jakarta Persistence API. It is a specification i.e. set of rules and it is further implemented by any ORM framework like Hibernate, Toplink, Eclipselink, IBatis etc.

This allows developers to switch from one ORM to another without making changes into Java code and due to this it brings loose coupling.

There are 4 basic annotations in use:

1. *@Entity*  
2. *@Table*  
3. *@Id*  
4. *@Column*

*@Entity*:  
Applied at the class level to mark that class as an entity class. It is mandatory as long as annotation based mapping is concerned.

*@Table*:  
Applied at the class level to map the entity class to some table in relational database. It is optional and it defaults to unqualified name of the class.  
*@Id*:  
Applied either at the field level or getter method level of the field. It is mandatory and used to declare the field as an ID field.

*@Column*:  
Applied either at the field level or getter method level of the field. It is used to map field to the column of database table. It is optional and it defaults to the field name.

Programmatic Configuration:  
In this approach, database configuration setup is done by writing a Java code.  The *Configuration* class provides relevant methods for adding properties e.g. *setProperty()*.

Performing data retrieval:  
In order to perform data retrieval, *Session* interface provides *find()* method. It is used to fetch a record based upon its identity. It mainly works upon 2 things:

1. *Class* type of entity class  
2. *ID*

Since it results into DQL operation i.e. SELECT query, *Transaction* is not required.

Performing Data Update:  
In case of UPDATE, it is necessary to find the data that needs to be updated. This is done using *Session.find()*. Once the data is loaded, its state can be modified by calling relevant setter methods. However, this changes state of Java object but not database. In order to complete UPDATE operation, the new state must be reflected to database. This is done upon committing the transaction.

Performing Data Deletion:  
In this case, it is necessary to find the data that needs to be deleted. This is done using *Session.find()*. Once it is found, it can be deleted using *Session.remove()*. The actual deletion takes place upon committing the transaction.

**Day 5:**  
Persistence Life Cycle:  
In any persistence oriented technology, there is one and only one object solely responsible for handling persistence related operations (CRUD). It is commonly known as Persistence Context.  
E.g. In JDBC it is *java.sql.Connection,* in Hibernate it is *org.hibernate.Session* and in JPA it is *jakarta.persistence.EntityManager*.

The object of an entity class goes through several stages which are associated with the persistence context i.e. *Session* in case of Hibernate.

There are 4 states:

1. TRANSIENT  
2. PERSISTENT  
3. DETACHED  
4. REMOVED

TRANSIENT:  
When the entity is not yet associated with the persistence context, it is said to be in TRANSIENT state. In this case, the entity does not have its own identity.

PERSISTENT:  
When the entity is associated with the persistence context, it is said to be in PERSISTENT state. In this case, the entity has its own identity. This means that the state held by entity is synchronized with database once the transaction is committed.

DETACHED:  
When the persistence context with which the entity is attached gets closed, that entity is said to be in DETACHED state. In this case, the state held by entity is not synchronized with database.

REMOVED:  
When the relevant entity is removed from the persistence store, it is said to be in REMOVED state.

Re-Attachment:  
Sometimes, in a business application there might some long running transactions. In this case, it is not recommended to keep the *Session* alive as the transaction is taking longer time. Therefore, the *Session* is closed. This causes the entity to enter into DETACHED state. Whatever changes are made to this entity are not taken into consideration because it is in DETACHED state. In order to do so, it needs to be made PERSISTENT again. This is called as Re-Attachment. This is especially required for performance optimization. This is done using *merge()* method of *Session* interface.

Associations / Relationships:  
In a business application, there are different types of entities and these entities are related to each other depending upon the requirement. In this scenario, it is necessary to map these relationships to the corresponding tables in database. This is known as Association Mapping.

In object oriented programming model, there are 4 types of relationships:

1. One to One  
2. One to Many  
3. Many to One  
4. Many to Many

These relationships are further having 2 types:

1. Unidirectional  
2. Bidirectional

This seems that there are total 8 relationships but in reality, they are 7 because One to Many Bidirectional and Many to One Bidirectional are same.

Unidirectional Associations:  
In this association, one entity holds reference or references to another entity; but the 2nd entity does not hold any reference back to 1st.

One to One Unidirectional:  
In this, one entity holds a single reference to another; but the 2nd does not hold anything back to 1st.  
In order to implement One to One association, JPA provides *@OneToOne* annotation. It can be applied either at the field level or getter method level of the field. Since it establishes relationship between 2 tables, it is necessary to map foreign-key column as well. This is done using *@JoinColumn* annotation. It can be applied either at the field level or getter method level of the field.

One to Many Unidirectional:  
In this, one entity holds a collection of references to another; but the 2nd does not hold anything back to 1st.  
In order to implement One to Many association, JPA provides *@OneToMany* annotation. It can be applied either at the field level or getter method level of the field. The foreign key column is configured using the same annotation i.e. *@JoinColumn*.

Bidirectional Associations:  
In this association, both the entities hold reference or references to each other. In order to make the association bidirectional, developer must set both ends of the association; otherwise it results into the problem of data inconsistency.  
This leads to another problem. Since both ends are set, Hibernate tries to update foreign key column twice i.e. from both ends. This increases the number of database calls unnecessarily and due to which performance gets hampered.  
In order to address this problem, it is necessary to intimate Hibernate that which end of the association should be taken into consideration. The end that is taken into consideration is called as OWNING side and the other end is called as INVERSE side. Once it is done, Hibernate ignores changes made to the INVERSE side and considers only when they are made to the OWNING side.

Many to Many Bidirectional:  
In this case, both the entities hold references to each other. In order to implement Many to Many association, JPA provides *@ManyToMany* annotation. It can be applied either at the field level or getter method level of the field. In order to indicate the INVERSE side, *@ManyToMany* annotation provides *mappedBy* attribute. It specifies name of the property used in the entity class that acts as an OWNING side. Once it is specified, the relevant entity in which it appears becomes INVERSE side and the other entity automatically becomes the OWNING side.

In Many to Many associations, to establish relationship it is always necessary to have a third table that is commonly referred as a Junction Table or a Join Table. In order to configure such a table, JPA provides *@JoinTable* annotation. It can be applied either at the field level or getter method level of the field defined within the entity class that represents OWNING side.

**Day 6:**  
Querying the Database:  
Hibernate supports performing query operations on database tables. It is used to fetch meaningful results from the database table. The *find()* method from *Session* interface can also be used to fetch data from database table but it has one limitation. It can find only one record i.e. based upon identity. In order to fetch multiple records, query operations are required.  
Every ORM framework provides its own query language to perform query operations. In case of Hibernate, it is HQL i.e. Hibernate Query Language. Since relational database understands only SQL format, these HQL specific queries are converted into SQL and fired on database.

Working with HQL:  
HQL just like SQL provides several clauses out of which 2 are commonly used:

1. FROM  
2. SELECT

FROM:  
It is the simplest form of HQL. It directly loads a list of entity class objects and therefore processing becomes very easy. In order to perform query operations first it is necessary to configure some query string. Hibernate provides a *Query* interface that can be used to perform query operation. Its reference is obtained using *createQuery()* method that makes use of the query string.

Although FROM clause is very easy to handle, it has one drawback. Since it loads the entire data of the entity and if the whole data is not used, it leads to memory implications. This problem can be resolved using SELECT clause. It allows to load only that particular data which is must. This results into memory allocation as per the requirement.

SELECT:  
It is used to select specific fields of the entity. This results into conservation of memory. It loads a list holding elements of an array of type *java.lang.Object*. Due to this behavior, processing becomes difficult.

Working with Parameterized Queries:  
Sometimes, it is necessary to fetch data based upon some condition. This is possible by executing parameterized queries. HQL provides WHERE clause to accomplish this.

The parameterized query can be written by sending parameters in 2 ways:

1. Indexed Parameters  
2. Named Parameters

Indexed Parameters:  
In this case, every parameter has index value that starts from 1 and increments by 1 moving from left to right. It is denoted by ‘?\<index\>’ notation.

Named Parameters:  
In this case, instead of index, every parameter has some name assigned to it. The name is denoted by ‘:\<name\>’ notation.

Working with Constructor Expression:  
It is a special feature that allows to build an object of a Java bean based upon HQL query string. It can resolve the problem of complexity regarding data processing using SELECT clause.

Performing query operations without query:  
It is possible to perform query operations without writing the actual query. This is done using a special API known as *Criteria* API. It is used to perform query operations using regular Java semantics i.e. via method invocations etc. It mainly provides 2 interfaces:

1. *CriteriaBuilder*  
2. *CriteriaQuery*

*CriteriaBuilder*:  
Used to build some criterion as per the requirement.

*CriteriaQuery*:  
Used to perform query operations based upon the criterion built by *CriteriaBuilder*.

Spring:  
Spring is a Java based framework meant for handling various aspects of the application. Unlike Hibernate, it is not intended for doing only one thing; rather it handles several things e.g. it can be used to acquire enterprise services within the application.

Why Spring:  
Prior to Spring, enterprise services could be acquired using a server side component known as EJB i.e. Enterprise Java Bean. Even though EJB was capable of acquiring enterprise services, it had limitations.

1. Coding Complexity  
2. Application Server is must  
3. Difficulty in Unit Testing  
4. Tight Coupling with Application Server

Spring can be used to eliminate these problems:

1. Coding Simplicity  
2. Application Server is optional  
3. Simplifies Unit Test  
4. Loosely Coupled

Spring Architecture:  
Like Jakarta EE, Spring also follows Component Driven Architecture. A component is an application level re-usable piece of code and it is of 2 types: Unmanaged and Managed. In general, Java SE platform consists of Unmanaged Components whereas Jakarta EE platform consists of Managed Components.

In Java SE, even though components are Unmanaged, they are independent of any library whereas in Jakarta EE, even though components are Managed, they always need to depend upon some library e.g. servlet specific class must always need to depend upon servlet API i.e. HttpServlet.  
Spring provides dual service. It can manage the components even though they are simple Java classes i.e. independent of any library.

Spring Modules:  
Spring handles several things through several modules. Every module has its own significance. The most commonly used modules are:

1. Spring Core  
2. Spring AOP  
3. Spring Data Access  
4. Spring MVC  
5. Spring REST  
6. Spring Security  
7. Spring Cloud  
8. Spring AI

Spring Core:  
It is the module present at the base. It is the foundation for all the other modules. It provides core functionalities for the application.

Spring AOP:  
AOP stands for Aspect Oriented Programming. It is a set of principles that allows to decouple (separate) secondary concerns from primary concerns.

Spring Data Access:  
Spring does not attempt to connect to database directly; rather it provides several hooks (adapters) for interaction with database through several persistence related technologies like JDBC, Hibernate, JPA etc.

Spring MVC:  
Spring provides MVC module for building web applications. MVC stands for Model-View-Controller. It is a commonly used design pattern for building web applications.

Spring REST:  
Spring provides REST module for building restful web services. It makes use of Spring MVC for the creation of REST end points. REST stands for Representational State Transfer. It is standard used by client and server for communication.

Spring Security:  
It is used to secure resources within an application. Typically, it is handled at 2 levels:

1. Authentication  
2. Authorization

Spring Cloud:  
It is used to acquire cloud based support for the application. It allows to make use of cloud based infrastructure for deployment of the application.

Spring AI:  
It is used to integrate with different types of LLMs for handling AI oriented operations.

Spring Core:  
It is the module present at the base. It is the foundation for all the other modules. It mainly provides 2 core functionalities:

1. Bean Management  
2. Dependency Injection

Bean Management:  
In order to get the component managed by Spring’s environment i.e. container, it is necessary to declare that component to the environment of Spring.   
Any component that is declared to the environment of Spring is called as a Bean or a Spring Bean. Once a bean is declared, Spring can manage its life cycle and therefore it is known as Bean Management.

Getting Started:

1. Setup Development Environment  
* JDK  
* IDE (Eclipse)  
* Spring Library JARs  
2. Create an Interface  
   Spring promotes programming by interfaces and therefore in general bean specific classes implement some interface.  
3. Create an Implementation Class  
   This class implements the interface and overrides its method. This method will be invoked by a client program  
4. Declare a bean of the class type to Spring’s Environment  
   Once the class is defined, the object of that class needs to be managed by Spring. This is done by declaring a bean of that class type to Spring’s environment. It is done by 2 ways:  
* Using XML  
* Using Annotations  
    
  In case of XML, the file can have any name but by convention it is *spring-config.xml*. This file can be placed anywhere that means within the project or even outside the project but within the project is recommended. Ideally, it has to be placed under *src/main/resources* folder.  
5. Write the client program  
   Once a bean is declared to Spring’s environment, it can be requested anytime by a client program. In order to request for the bean, Spring provides one service called as *ApplicationContext*. It is an interface having several implementation classes. The most commonly used class is *FileSystemXmlApplicationContext*. Once the context is initialized, it can be used to obtain the bean using *getBean()* method.

Working with *ApplicationContext*:  
Spring provides a service called as *ApplicationContext* for loading beans. It is an interface having several implementation classes.

*FileSystemXmlApplicationContext*:  
It is a class used to load application specific context from the XML file located on the file system. Therefore, it needs the file path.

*ClassPathXmlApplicationContext*:  
It is a class used to load application specific context from the XML file located in the application’s classpath. If the file is present under *src/main/resources*, it automatically gets added into project’s classpath.

Dependency Injection:  
Beans declared to Spring’s environment may have dependencies. In this case, Spring has to inject those dependencies into the bean and return that bean back to the client. This technique is known as Dependency Injection.

Dependency Injection (DI) is also known as Inversion of Control (IOC) as the control is now shifted from client program to Spring’s container.

While injecting values into dependent properties, Spring can invoke setter methods or parameterized constructor based upon configuration. If setter methods are used, it is called as Setter Injection and if parameterized constructor is used, it is called as Constructor Injection.

Annotation Based Configuration:  
Spring provides an alternative to XML for declaring beans and it is called as annotation based configuration. Even though XML brings loose coupling, it has several drawbacks:

1. It is lengthy  
2. It is time-taking  
3. It is error-prone

These problems can be resolved using annotation based configuration as it fosters rapid application development.

The annotation based configuration is divided into 2 types:

1. Java Based Configuration  
2. Pure Annotation Based Configuration

Java Based Configuration:  
In this approach, beans are declared to Spring’s environment using traditional Java semantics i.e. using *new* keyword.  
In order to declare the beans, it is necessary to define a Java class that is called as configuration specific class. This class can have any name but by convention, it is *SpringConfig*. In order to intimate Spring about this class as a configuration specific class, it must be annotated with *@Configuration* annotation.

Once the configuration specific class is defined, it can be used to declare beans. It is done by defining a method that returns an object of the class of which a bean is to be declared. In order to intimate Spring about this method as a bean declaration method, it must be annotated with *@Bean* annotation. By default the bean gets declared with an ID that is the method name.

Once the bean is declared, it can be accessed by a client program anytime. Spring provides a class called as *AnnotationConfigApplicationContext* for loading the beans.

Bean Loading:  
The bean that is declared to Spring’s environment gets instantiated by Spring itself. This process is known as Bean Loading. There are 2 types of bean loading:

1. EAGER  
2. LAZY

EAGER:  
It is the behavior Spring follows by default. Spring instantiates the bean as soon as *ApplicationContext* is initialized. It does not wait for client program to make a request for the bean.

LAZY:  
In this case, Spring instantiates the bean only when client program makes a request for it. In order to declare bean LAZY, *@Lazy* annotation is used. It is to be applied at the bean declaration method level.

**Day 7:**  
Bean Life Cycle:  
The bean declared to Spring’s environment goes through several stages as per the following:

* INSTANTIATE  
* POPULATE PROPERTIES  
* SET BEAN NAME  
* SET BEAN FACTORY  
* SET APPLICATION CONTEXT  
* POST PROCESS BEFORE INITIALIZATION  
* POST CONSTRUCT  
* AFTER PROPERTIES SET  
* CUSTOM INITIALIZATION  
* POST PROCESS AFTER INITIALIZATION  
* READY  
* PRE DESTROY  
* DESTROY  
* CUSTOM DESTROY

INSTANTIATE:  
At this stage, bean is instantiated by container.

POPULATE PROPERTIES:  
Container looks for the dependent properties if any and populates them.

SET BEAN NAME:  
If the bean class implements *BeanNameAware* interface, it invokes *setBeanName()* method and passes ID of the bean to the method.

SET BEAN FACTORY:  
If the bean class implements *BeanFactoryAware* interface, it invokes *setBeanFactory()* method and passes the reference of type *BeanFactory* interface to the method.

SET APPLICATION CONTEXT:  
If the bean class implements *ApplicationContextAware* interface, it invokes *setApplicationContext()* method and passes the reference of type *ApplicationContext* interface to the method.

POST PROCESS BEFORE INITIALIZATION:  
If there is any *BeanPostProcessor* interface implementation, its *postProcessBeforeInitialization()* method is invoked.

POST CONSTRUCT:  
If there is any method within the bean class defined and annotated with *@PostConstruct* annotation, it gets invoked.

AFTER PROPERTIES SET:  
If the bean class implements *InitializingBean* interface, its *afterPropertiesSet()* method gets invoked.

CUSTOM INITIALIZATION:  
If the bean class implements any customized method for initialization, it gets invoked.

POST PROCESS AFTER INITIALIZATION:  
If there is any *BeanPostProcessor* interface implementation, its *postProcessAfterInitialization()* method is invoked.

READY:  
At this stage bean is ready to be used by client.

PRE DESTROY:  
If there is any method within the bean class defined and annotated with *@PreDestroy* annotation, it gets invoked.

DESTROY:  
If the bean class implements *DisposableBean* interface, its *destroy()* method gets invoked.

CUSTOM DESTROY:  
If the bean class implements any customized method for destroy, it gets invoked.

Bean Scopes:  
Every bean declared to Spring’s environment has some scope. There are 5 types of scopes:

1. singleton  
2. prototype  
3. request  
4. session  
5. global-session

singleton:  
It is the default scope of the bean. If the same bean is requested multiple times, Spring returns the same object.

prototype:  
It is in contrast to singleton. If the same bean is requested multiple times, Spring returns new object every time. To modify scope, Spring provides *@Scope* annotation. It is to be applied at the bean declaration method level.

request:  
It is applicable in Spring MVC environment only. It binds the bean to the object of type *jakarta.servlet.http.HttpServletRequest*.

session:  
It is applicable in Spring MVC environment only. It binds the bean to the object of type *jakarta.servlet.http.HttpSession*.

global-session:  
It is applicable in Sprint Portlet environment only.

Bean Wiring:  
When a bean depends upon another bean, Spring has to build inner bean, wire it with the outer bean and then return the outer bean back to the client. This process is known as Bean Wiring.

There are 2 types of bean wiring:

1. Explicit  
2. Implicit

Explicit:  
In this approach, which bean is to be wired is mentioned explicitly. 

Implicit:  
In this approach, instead of mentioning the bean to be wired explicitly, Spring automatically figures it out and wires it. Hence this type of bean wiring is also called as auto wiring. Spring provides *@Autowired* annotation to achieve this. It can be applied either at the field level, setter method level of the field, parameterized constructor level provided the constructor accepts the relevant parameter of that type or even any other method provided the method accepts the relevant parameter of that type.

How Auto-wiring works:  
Spring identifies type of the field being auto-wired. Then it tries to search for the bean of that type in the configuration unit. If found, wires that bean.

What if, bean is not found?  
If bean is not found, it results into *UnsatisfiedDependencyException* because the default behavior of auto-wiring is MANDATORY. It can be changed to OPTIONAL using the setting *\[required \= false\]*.

What if multiple beans are found?  
If multiple beans are found, it results into an ambiguity and throws same exception. In order to resolve this ambiguity, Spring provides 2 annotations:

1. *@Primary*  
2. *@Qualifier*

*@Primary*:  
Used at the bean declaration method level to mark that bean as PRIMARY.

*@Qualifier*:  
Used at the same level as that of *@Autowired* annotation. Specifies ID of the bean that is to be qualified.

Pure Annotation Based Configuration:  
In this approach, beans are not declared using typical Java semantics i.e. *new* keyword, method definitions etc; rather they are declared using several stereo-type annotations.   
E.g. Spring provides an annotation known as *@Component* that is to be applied at the class level to mark that class as a component specific class so that Spring can manage it.  
However, Spring cannot pickup this class unless the package in which this class resides gets scanned. In order to perform scanning, Spring provides *@ComponentScan* annotation. It is to be applied at the configuration specific class level. If package name is not mentioned, by default it scans the same package in which configuration specific class is available.

Spring AOP:  
AOP stands for Aspect Oriented Programming. It is a set of principles that allows to decouple (separate) secondary concerns from primary concerns.

Since secondary concerns are decoupled from primary concerns, it brings 2 benefits:

1. Modularity  
2. Reusability

These secondary concerns cut across several points within the application and hence they are also called as cross cutting concerns e.g. logging, transaction management, security etc.

AOP Terminologies:  
In Spring AOP, there are 5 terminologies in use:

1. Advice  
2. Join Point  
3. Point Cut  
4. Aspect  
5. Proxy

Advice:  
It defines WHAT and WHEN of an aspect.

Join Point:  
It is the probable location where an aspect CAN BE plugged-in.

Point Cut:  
It is the exact location where an aspect IS TO BE plugged-in.  
It defines WHERE of an aspect.

Aspect:  
It is the combination of Advice and Point Cut. It defines WHAT, WHEN as well as WHERE.

Proxy:  
It is an object used to intercept the request. It acts as a mediator between the client program and the actual target object. When the client program invokes a method on the target object, proxy comes in between and intercepts the request.

Weaving:  
In AOP, proxy comes in between and intercepts the request. The process of proxy generation is called as weaving. In general, weaving is of 3 types:

1. Compile Time  
2. Class Load Time  
3. Runtime

Compile Time:  
In this case, proxy is generated when the target class is compiled.

Class Load Time:  
In this case, proxy is generated when the target class is loaded.  
Runtime:  
In this case, proxy is generated at runtime i.e. during execution itself.

In Spring AOP, weaving always takes place at runtime.

Types of Advices:  
In Spring AOP, advices are divided into 5 types:

1. Before Advice  
2. After Returning Advice  
3. After Throwing Advice  
4. After Advice  
5. Around Advice

Before Advice:  
It is used to handle the functionality before the execution of target method.

After Returning Advice:  
It is used to handle the functionality after successful execution of target method.

After Throwing Advice:  
It is used to handle the functionality when the target method throws some exception.

After Advice:  
It is used to handle the functionality irrespective of whether the target method executes successfully or not.

Around Advice:  
It is not a separate advice; rather it is a combination of all the above mentioned advices.

AOP Support in Spring:  
AOP in Spring is supported by a 3rd party library known as AspectJ. It provides several annotations.

* *@Aspect*  
* *@Before*  
* *@AfterReturning*  
* *@AfterThrowing*  
* *@After*  
* *@Around*  
* *@Pointcut*

*@Aspect*:  
Applied at the class level to mark the class as an aspect.

*@Before*:  
Applied at the method level so that the method gets invoked before the execution of target method.

*@AfterReturning*:  
Applied at the method level so that the method gets invoked after successful execution of target method.

*@AfterThrowing*:  
Applied at the method level so that the method gets invoked when the target method throws some exception.

*@After*:  
Applied at the method level so that the method gets invoked irrespective of whether the target method executes successfully or not.

*@Around*:  
Applied at the method level for configuring Around Advice.

*@Pointcut*:  
Applied at the method level to mark the method as a point cut. This method is just used for forward referencing. It does not participate in the execution.

Enabling Proxy Generation:  
Even though proxy comes in between and intercepts the request, by default proxy generation is disabled because all beans may not be required to be advised. But the beans for which aspect is to be plugged-in, for them it is necessary to enable proxy generation. This is possible using an annotation *@EnableAspectJAutoProxy*. It is to be applied at the configuration specific class level.  
Getting Started:

1. Setup Development Environment  
* JDK  
* IDE (Eclipse)  
* Spring Library JARs  
* AspectJ Library JARs (aspectjweaver, aspectjrt)  
2. Create a bean class (Target)  
3. Create an aspect oriented class  
4. Create a configuration specific class  
5. Write the main class

Working with Around Advice:  
In Spring AOP, it is possible to combine all the advises into a single advice that is called as Around Advice. Since it is a single advice responsible for handling the entire functionality, it defines only one *public* method and all the remaining methods are *private* methods. This *public* method is used to invoke all the *private* methods relevant to advice specific functionality. However, these methods have to be called with proper demarcation e.g. in between the methods pertaining to Before Advice and After Returning Advice, control should jump to the target method.

This is possible by using an interface known as *ProceedingJoinPoint*. It provides a method called as *proceed()* that allows to invoke the target. Its reference can be injected into method signature using Spring’s Dependency Injection feature. In order to configure this method as an Around Advice, it is to be annotated with *@Around* annotation.

**Day 8:**  
Spring MVC:  
Spring framework provides a module known as Spring MVC that is meant for developing web applications.

MVC:  
MVC stands for Model-View-Controller. It is a commonly used design pattern or architecture for building web applications. It is not tied to any specific technology. All technologies like Dot Net, Python and Java make use of MVC for building web applications.

Model:  
It is responsible for handling business logic of the application. It is also responsible for holding application specific data. In Jakarta EE enabled applications, it is implemented using either simple Java classes or EJBs (Enterprise Java Beans).

View:  
It is responsible for handling presentation logic of the application. It is used either to accept data from end user or present the same to the user. In Jakarta EE enabled applications, it is implemented using either HTML or JSP pages.

Controller:  
It is responsible for handling navigation and workflow of the application. It is used to bridge the gap between Model and View. In Jakarta EE enabled applications, it is implemented using Servlets.

Types of MVC:  
MVC architecture is divided into 2 types:

1. MVC 1  
2. MVC 2

MVC 1:  
In this approach, all the 3 aspects i.e. Model, View and Controller are handled using JSPs. Since everything is taken care by JSP, it is also called as page-centric architecture. Since it leads to tight coupling, it is not recommended.

MVC 2:  
In this approach, all the 3 aspects i.e. Model, View and Controller are separated from each other. Model is taken care by simple Java classes or EJBs, View is by JSPs and Controller is by Servlets. Since the entire navigation and workflow is handled by servlets, it is also called as servlet-centric architecture. Since it leads to loose coupling, it is highly recommended. 

MVC in Spring MVC:  
Spring MVC is completely based upon MVC 2 architecture and therefore it enforces standard practices.

Benefits:

1. Standard Practices  
2. Smooth Workflow  
3. Rich Tag Library  
4. Supports Different View Technologies  
5. Supports Different View Options

Spring MVC Add-On:  
Apart from MVC 2, Spring MVC follows one more design pattern known as Front Controller. It is a single servlet present within the application and it is responsible for handling the entire navigation and workflow. Every request made by client first hits this front controller and then further delegation takes place.

Spring MVC Components:  
Spring MVC mainly consists of 5 components:

1. Front Controller  
2. Controller  
3. Model  
4. View  
5. View Resolver

Front Controller:  
It is a single controller servlet present within the application responsible for accepting all the incoming requests. It is predefined by Spring MVC and it is called as *DispatcherServlet*. It needs to be configured in such a way that it can accept all the incoming requests.

Controller:  
It is a component responsible for handling the request. It may call Model for further processing. It returns a view name back to front controller. It is to be user defined and it is provided using a simple Java class.

Model:  
It is a component responsible for handling business logic of the application. It also stores application specific data. It is to be user defined and it is provided using a simple Java class.  
View:  
It is a component responsible for handling presentation logic of the application. It is to be user defined and generally provided using JSPs.

View Resolver:  
The data returned from controller back to front controller is the view name. Front controller has to resolve the actual view based upon certain properties including view name. This is done using a component known as View Resolver. It is predefined by Spring MVC but it needs to be configured. There are several view resolvers available but the most commonly used view resolver is *InternalResourceViewResolver*.

Getting Started with Spring Boot:  
Spring Boot is a Java based framework that extends the functionality of Spring framework. It can be used to simply development using Spring features and therefore it is widely used in Spring based projects.

Key Features:

1. Simplified Dependency Management  
2. Minimized Configuration  
3. Simplified Server Environment

Creating Spring Boot Project:  
In order to start with Spring Boot, it is necessary to create a Spring Boot project. It can be done using several options:

1. Spring Boot Starters (Plug-Ins available with some IDEs e.g. STS)  
2. Spring Boot CLI (Command Line Interface)  
3. Spring Initializer (Web Interface \=\> start.spring.io)

Spring Boot Core API:  
The core API of Spring Boot mainly provides 2 things:

1. *@SpringBootApplication*  
2. *SpringApplication*

*@SpringBootApplication*:  
It is an annotation to be applied at the class level. It is a combination of 3 annotations:

1. *@Configuration*  
2. *@ComponentScan*  
3. *@EnableAutoConfiguration*

Due to this behavior, it can be used to configure beans and perform package scanning as well.

*SpringApplication*:  
It is a class used to bootstrap the application. It provides a *static* method called as *run()* that is used to kick start the embedded Tomcat if present within the application.

Getting Started with Spring MVC:

1. Create a Spring Boot project with WEB dependency.  
2. Configure Front Controller  
   In Spring MVC, all the requests hit to one and only component i.e. Front Controller. It is predefined by Spring MVC using the class known as *DispatcherServlet*. However, it needs to be configured in such a way that it accepts all the requests. If Spring Boot is used, it gets configured automatically with the desired URL mapping.  
3. Create a View  
   Spring MVC provides support for several view based technologies; however the most commonly used view type is JSP. It is to be user defined.     
4. Create a Controller:  
   The request made by client needs to be handled for further processing. It is done by defining a controller which is a simple Java class. To mark that class as a controller, it needs to be annotated with *@Controller* annotation. Once the class is defined, it can be used to handle HTTP requests. This is done by defining a method that returns a view name. This method is considered as a request-handling method. In order to configure the method as a request-handling method, it needs to be annotated with *@RequestMapping* annotation.  
5. Configure View Resolver  
   The value returned from controller to front controller is the view name. Front controller has to resolve the view based upon this view name with additional properties. This is done using a component known as View Resolver. It is predefined by Spring MVC but it needs to be configured. There are several view resolvers available; but the most commonly used view resolver is *InternalResourceViewResolver*. It is configured by Spring Boot based upon 2 properties: *prefix* and *suffix*.

Processing HTML Form:  
In a web application, client sends data towards server using HTML form. Server needs to capture this data, process it and generate the response. This is known as HTML Form Processing.  
The data sent by client is attached to the object of type *HttpServletRequest* in the form of \[name=value\] pair. In order to capture this data, *HttpServletRequest* type of object is to be used. It can be injected into request-handling method using Spring’s DI feature.

Retrieving Request Parameters without *HttpServletRequest*:  
It is possible to retrieve request parameters without relying upon *HttpServletRequest*. This is done by accepting parameters in the request-handling method. However, to capture the data, it is necessary to bind request parameters with local variables declared in the request-handling method. It is done using *@RequestParam* annotation. It is to be applied at the local variable level declared in method signature.

Rendering Data in View:  
Rendering client specific data in the resultant view is a very common requirement. In this case, first it is necessary to store data into some model object. Spring MVC provides a corresponding interface called as *Model* to handle this. In order to use, it needs to be injected in the request handling method. Once it is injected, it can be used to add data using several methods e.g. *addAttribute()*. However, this data is attached at REQUEST level by default. In order to attach the data at SESSION level, *@SessionAttributes* annotation is used. It is to be applied at the controller specific class level.

Spring REST:  
Spring Framework provides a module known as Spring REST that is meant for building Restful Web Services.  
REST stands for Representational State Transfer. It is a standard used by client and server for communication. REST is also a type of web service.

What is a Web Service?  
Web Service is a software system designed to have Machine-to-Machine, Inter-Operable Communication, Over the Network.

Machine-to-Machine:  
In the context web service, there are mainly 2 entities involved:

1. Service Provider  
2. Service Consumer

Service Provider:  
It is an individual or an organization that defines the service and makes it available to others.

Service Consumer:  
It is an application that consumes the service.  
The service provider and service consumer, both are hosted on different machines.

Inter-Operable Communication:  
The service provider defines the service without knowing about the details of consumer in advance. E.g. the provider might have defined the service using Java running on Linux and the consumer might be developed in Dot Net running on Windows. Even though technology domains are different, operating systems are different, they can communicate smoothly. This is known as Inter-Operable Communication.

Over the Network:  
Since provider and consumer are hosted on different machines, they communicate with each other using some network protocol.

Types of Web Services:  
There are 2 types of web services:

1. SOAP Based  
2. Restful

SOAP Based:  
SOAP stands for Simple Object Access Protocol. It is a standard used by client and server for communication. Client and server communicate with each other by exchanging data in the form of XML and protocol used for sending or receiving data is HTTP. Hence it is a combination of XML and HTTP that is known as SOAP.

Restful:  
Restful web service is another approach of handling interactions between client and server. Restful web services are also commonly referred as REST APIs or even REST end points.

REST stands for Representational State Transfer. Unlike SOAP based web services, REST works with plain HTTP protocol.

Representational:  
When a client makes a request for some data, server populates that data as per its own standard and sends it back to the client. When it arrives on client side, the client consumes that data in any format that is suitable to the client itself. Once the data is consumed, it can be represented on as need basis. If the client is any UI based technology like Angular, React etc, the most commonly used format is JSON i.e. Java Script Object Notation.

State:  
The state of a resource can be populated on server side or even on client side. When client requests for some data, it is populated on server side and when client sends some data, it is populated on client side.

Transfer:  
The state populated on one side needs to be made available on another side. This is possible by transferring the state.

**Day 9:**  
Implementing REST:  
Since REST is information-centric and completely based upon plain HTTP protocol, it is not tied to any specific technology. All popular technologies e.g. Java, Dot Net, Python and Node JS provide support for REST implementation.

In case of Java, there are several options available:

1. JAX-RS using Jersey Framework  
2. Spring MVC

Although several options are available, the most popular is Spring MVC through Spring Boot.

Creating REST End-Point:

1. Create Spring Boot project with WEB Dependency  
2. Expose the End-Point with some URL  
   In order to expose REST end-points, it is necessary to define a Java class annotated with *@Controller* annotation. Once the class is defined, it can be used to expose REST end-points. This is done by defining a method. However, in REST, the value returned from Controller back to Front Controller is the data and not the view name. In order to intimate server about this, Spring MVC provides an annotation known as *@ResponseBody*. It is to be applied at the return-type level.  
     
   Although *@ResponseBody* can serve the purpose, it is mandatory to be used every time while building a REST API. This problem can be resolved using an annotation known as *@RestController*. It is a combination of *@Controller* and *@ResponseBody*.  
   

Java-JSON Conversion:  
When server sends data towards client in the form of Java object, at the time of retrieval, client consumes that data in the form of JSON.   
Similarly, when client sends data towards server in the form of JSON, at the time of retrieval, server captures that data in the form of Java object.  
This conversion between Java and JSON is done by Spring MVC through a 3rd party library known as Jackson.

Layered Architecture:  
In any business application including REST, data is permanently maintained in some data store e.g. File System, Database or even LDAP. In this case the restful controller has to interact with the data store for further operations. This activity is decomposed into several layers which form a layered architecture.

The layered architecture mainly consists of 3 layers:

1. Controller Layer  
2. Service Layer  
3. Repository Layer (DAO Layer)

Controller Layer:  
It is responsible for handling client interactions. It handles requests coming from client and generates response back to the client. It is defined using a Java class annotated with *@RestController* annotation.

Service Layer:  
It is responsible for handling business logic of the application. It may receive data from controller layer or provide the same to the controller layer. It is defined using a Java class annotated with *@Service* annotation.

Repository Layer:  
It is responsible for handling interactions with data store. It is used to perform CRUD operations. It can be defined using a Java class annotated with *@Repository* annotation but not required in most of the applications especially while working with databases.

Working with Parameterized URLs:  
URLs in REST API may accept one or many parameters. The parameter values are unknown and for these unknown parameters, *‘{ }’* notation is used.  
E.g.  
/employees/{ID} \=\> Finding an Employee against its ID  
/employees/with-sal-between/{min}/and/{max} \=\> Finding employees earning salaries between minimum and maximum. 

The place holder used in the URL is commonly referred as path variable. The value present in the path variable needs to be captured and stored into the local variable declared in method’s signature. This is done using *@PathVariable* variable. It is to be applied at local variable level.

Performing CREATE Operation:  
Sometimes instead of retrieving data, client may want to create a new data on server. In this case, client sends HTTP POST request and server handles the same for further processing.  
The data sent by client gets attached to HTTP Request. When the request comes on server side, it is necessary to fetch that data from HTTP Request and bind it with the local reference variable declared in method signature. This is done using *@RequestBody* annotation. It is to be applied at local variable level.

Making HTTP POST request:  
When the server is configured to accept a POST request, its working can be tested by sending a POST request with some data typically in the form of JSON. This is done using some fake or dummy REST client like POSTMAN or Talend API Tester from Google Chrome.

Hitting the Database:  
In many business applications including REST, frequently data is stored into a database. In this case, it is necessary to interact with database for handling CRUD operations. This is possible using a separate module known as Spring Data Access.

It allows any Spring based application to interact with database through some persistence related technology like JDBC, Hibernate or even JPA.

If any of these technologies is used, developer still has to write some code for persistency. Even though the domain is different, the overall code for persistency remains same. Only the changing part is entity type and sometimes ID type. Once the entity type and the ID type information are mentioned, the entire code for persistency is generated by Spring. This is possible using an extension to Spring Data Access module known as Spring Data JPA.

Spring Data JPA provides several APIs but the most frequently used is an interface known as *JpaRepository*. It is a generic interface that works upon 2 things:

1. Entity Type  
2. ID Type

It can be customized by defining its sub interface.  
E.g.  
*public interface DoctorRepo extends JpaRepository\<Doctor,Integer\>*.

Once the interface is defined based upon entity type and ID type, the entire implementation for this interface is given by Spring framework.

The database configuration setup is done using configuration file which is *application.properties*.  
Performing UPDATE:  
To perform insertion, *JpaRepository* interface provides *save()* method. However, it is the same method that can be used to perform UPDATE operation as well. Actually, it is intended for handling UPSERT operation. If it receives a same value for ID field, it performs UPDATE otherwise INSERT.

The UPDATE operation is divided into 2 types:

1. Full UPDATE (Modifying all the fields)  
2. Partial UPDATE (Modifying some of the fields)

In general, for performing Full UPDATE, HTTP PUT request is made and for Partial UPDATE, HTTP PATCH request is made.

Working with HTTP Response:  
While implementing REST API, it is always important to send correct response back to the client based upon which client can take necessary action.  
E.g. If client is looking for something on server and if it is not available, server must send the response status as 404 i.e. NOT FOUND.

This can be done using several options out of which one is firing an exception. However, when the exception is fired, the response is sent with status as 500 i.e. Internal Server Error. In order to change the status, Spring provides *@ResponseStatus* annotation. It is to be applied at the exception specific class level.

